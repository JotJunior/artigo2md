"""Execução das ferramentas de leitura do assistente (chat-engine, tarefa 5.1; FR-008 a FR-011, FR-019, SC-008).

Sem banco, rede nem worker: `FakeStore` (paridade com o `Store` real) e `StubRpc` do teste de busca. O resultado de
cada ferramenta tem o formato de `contracts/chat-tools.md`; falha da busca ou do banco vira resultado de erro.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fake_store import FakeStore
from index_support import basis, eligible_document, project_with_source
from test_api_search import StubRpc, _model, index_texts

from artigo2md.api import search_service
from artigo2md.api.chat import tools
from artigo2md.api.deps import Services
from artigo2md.api.errors import ApiError
from artigo2md.api.settings import ApiSettings
from artigo2md.store import errors
from artigo2md.store.models import DOCUMENT_STATUSES

PASSAGE_KEYS = {"ref", "project_id", "project_name", "document_id", "document_name", "page_kind", "page_start",
                "page_end", "text", "outdated", "document_absent"}


def run(coro):
    return asyncio.run(coro)


class World:
    """Projeto A (dois documentos indexados e um pendente), projeto B (um indexado), projeto C arquivado."""

    def __init__(self):
        self.store = FakeStore(index_scope="real")
        self.rpc = StubRpc(vectors={"CPF-2024": basis(0)})
        self.services = Services(ApiSettings.from_env({}, Path("/nonexistent-cwd-for-tests")),
                                 store=self.store, rpc_client=self.rpc)
        run(self._seed())

    async def _seed(self):
        store = self.store
        self.a, source_a = await project_with_source(store, "Acervo A")
        self.b, source_b = await project_with_source(store, "Acervo B")
        self.c, source_c = await project_with_source(store, "Acervo C")
        self.model = await _model(store)
        for project, source, name, texts in (
            (self.a, source_a, "contrato.pdf", [("O contrato CPF-2024 define o prazo.", basis(0)),
                                                ("Anexo com a tabela de preços.", basis(1)),
                                                ("Cláusula final do contrato.", basis(2))]),
            (self.a, source_a, "relatorio.pdf", [("Resultado da avaliação dos sistemas.", basis(3))]),
            (self.b, source_b, "alheio.pdf", [("O contrato CPF-2024 do outro projeto.", basis(0)),
                                              ("Segundo trecho do outro projeto.", basis(4))]),
            (self.c, source_c, "antigo.pdf", [("Documento do projeto arquivado.", basis(5))]),
        ):
            request = await store.create_index_request(project.id, "full_load", 1)
            document, job = await eligible_document(store, project.id, source.id, f"/pdfs/{name}")
            await index_texts(store, request.id, document, job, self.model.id, texts)
            setattr(self, name.split(".")[0], document)
        self.pending, _ = await eligible_document(store, self.a.id, source_a.id, "/pdfs/pendente.pdf")
        await store.archive_project(self.c.id)

    async def conversation(self, project_id, mode="full"):
        conversation = await self.store.create_conversation(project_id, "teste", mode)
        await self.store.add_user_message(conversation.id, "pergunta")
        answer = await self.store.start_assistant_message(conversation.id)
        return conversation, answer.id

    def search(self, conversation, message_id, **arguments):
        parsed = tools.parse_arguments("search_passages", arguments)
        return run(tools.run_search_passages(self.services, conversation, message_id, parsed))

    def stats(self, conversation, **arguments):
        parsed = tools.parse_arguments("get_collection_stats", arguments)
        return run(tools.run_get_collection_stats(self.services, conversation, parsed))

    def neighbor(self, conversation, message_id, **arguments):
        parsed = tools.parse_arguments("get_neighbor_passage", arguments)
        return run(tools.run_get_neighbor_passage(self.services, conversation, message_id, parsed))


@pytest.fixture()
def world():
    return World()


def conv(world, project_id, mode="full"):
    conversation, message_id = run(world.conversation(project_id, mode))
    return conversation, message_id


# -- search_passages: escopo de um projeto (5.1.1) -----------------------------------------------------------


def test_search_in_a_project_records_the_passages_before_returning_them_with_the_contract_shape(world):
    conversation, message_id = conv(world, world.a.id)
    outcome = world.search(conversation, message_id, query="CPF-2024", limit=2)
    assert outcome.outcome == "ok" and not outcome.is_error
    result = outcome.result
    assert set(result) == {"content_notice", "passages", "coverage", "warnings", "truncated"}
    assert result["content_notice"] == tools.CONTENT_NOTICE and result["truncated"] is False
    assert len(result["passages"]) == 2 and all(set(p) == PASSAGE_KEYS for p in result["passages"])
    first = result["passages"][0]
    assert first["ref"] == 1 and "CPF-2024" in first["text"] and first["document_name"] == "contrato.pdf"
    assert (first["project_id"], first["project_name"]) == (world.a.id, "Acervo A")
    assert (first["page_kind"], first["page_start"], first["page_end"]) == ("page", 1, 1)
    assert first["outdated"] is False and first["document_absent"] is False
    recorded = run(world.store.list_passages(conversation.id))  # o registro existe e é a fonte da `ref`
    assert {p.ref: p.text for p in recorded} == {p["ref"]: p["text"] for p in result["passages"]}
    assert result["coverage"] == [{"project_id": world.a.id, "indexed": 2, "eligible": 3}]
    json.dumps(result)  # serializável


def test_the_same_chunk_keeps_its_ref_across_calls_and_new_chunks_get_the_next_ones(world):
    conversation, message_id = conv(world, world.a.id)
    first = world.search(conversation, message_id, query="CPF-2024", limit=1).result["passages"]
    again = world.search(conversation, message_id, query="CPF-2024", limit=1).result["passages"]
    assert [p["ref"] for p in first] == [p["ref"] for p in again] == [1]
    wider = world.search(conversation, message_id, query="contrato", limit=5).result["passages"]
    assert sorted(p["ref"] for p in wider) == list(range(1, len(wider) + 1))


def test_unknown_page_has_no_page_numbers(world):
    async def seed():
        project, source = await project_with_source(world.store, "Sem páginas")
        request = await world.store.create_index_request(project.id, "full_load", 1)
        document, job = await eligible_document(world.store, project.id, source.id, "/pdfs/sem.pdf")
        await index_texts(world.store, request.id, document, job, world.model.id,
                          [("Texto sem página conhecida.", basis(9))], page_kind="unknown")
        return project

    project = run(seed())
    conversation, message_id = conv(world, project.id)
    [passage] = world.search(conversation, message_id, query="página conhecida").result["passages"]
    assert (passage["page_kind"], passage["page_start"], passage["page_end"]) == ("unknown", None, None)


def test_partial_and_empty_coverage_notices_are_set_by_the_server(world):
    conversation, message_id = conv(world, world.a.id)
    assert set(world.search(conversation, message_id, query="contrato").notices) == {tools.NOTICE_PARTIAL_COVERAGE}

    async def empty():
        project, source = await project_with_source(world.store, "Vazio")
        await eligible_document(world.store, project.id, source.id, "/pdfs/nada.pdf")
        return project

    project = run(empty())
    conversation, message_id = conv(world, project.id)
    outcome = world.search(conversation, message_id, query="qualquer coisa")
    assert outcome.result["passages"] == [] and outcome.outcome == "ok"
    assert outcome.result["coverage"] == [{"project_id": project.id, "indexed": 0, "eligible": 1}]
    assert set(outcome.notices) == {tools.NOTICE_EMPTY_INDEX, tools.NOTICE_PARTIAL_COVERAGE}
    assert run(world.store.list_passages(conversation.id)) == []


def test_project_scope_refuses_another_project_without_searching(world):
    conversation, message_id = conv(world, world.a.id)
    outcome = world.search(conversation, message_id, query="CPF-2024", project_id=world.b.id)
    assert outcome.is_error and outcome.result["error"]["code"] == "out_of_scope" and outcome.outcome == "failed"
    assert outcome.notices == () and world.rpc.embedded == []
    assert world.search(conversation, message_id, query="CPF-2024", project_id=world.a.id).outcome == "ok"


# -- search_passages: escopo "todos" (5.1.2) -----------------------------------------------------------------


def test_all_scope_interleaves_active_projects_by_position_and_skips_archived_ones(world):
    conversation, message_id = conv(world, None)
    outcome = world.search(conversation, message_id, query="CPF-2024", limit=4)
    passages = outcome.result["passages"]
    assert world.c.id not in {p["project_id"] for p in passages}  # arquivado fora de "todos"
    assert [p["project_id"] for p in passages][:2] == [world.a.id, world.b.id]  # 1º de cada, em ordem de id
    assert [item["project_id"] for item in outcome.result["coverage"]] == [world.a.id, world.b.id]
    assert len(passages) == 4


def test_all_scope_project_id_restricts_to_an_active_project_and_refuses_the_rest(world):
    conversation, message_id = conv(world, None)
    only_b = world.search(conversation, message_id, query="CPF-2024", project_id=world.b.id)
    assert {p["project_id"] for p in only_b.result["passages"]} == {world.b.id}
    for forbidden in (world.c.id, 2**40):  # arquivado e inexistente
        outcome = world.search(conversation, message_id, query="CPF-2024", project_id=forbidden)
        assert outcome.is_error and outcome.result["error"]["code"] == "out_of_scope"


def test_all_scope_covers_at_most_20_projects_and_warns(world):
    async def many():
        for index in range(tools.MAX_SCOPE_PROJECTS):
            await world.store.create_project(f"Extra {index:02d}")

    run(many())  # A e B + 20 extras = 22 ativos
    conversation, message_id = conv(world, None)
    outcome = world.search(conversation, message_id, query="CPF-2024")
    assert len(outcome.result["coverage"]) == tools.MAX_SCOPE_PROJECTS
    assert tools.WARNING_SCOPE_CAP in outcome.result["warnings"]


def test_all_scope_keeps_the_projects_that_answered_when_one_fails(world, monkeypatch):
    original = search_service.SearchService.search

    async def flaky(self, project_id, request):
        if project_id == world.a.id:
            raise ApiError("search_unavailable")
        return await original(self, project_id, request)

    monkeypatch.setattr(search_service.SearchService, "search", flaky)
    conversation, message_id = conv(world, None)
    outcome = world.search(conversation, message_id, query="CPF-2024")
    assert outcome.outcome == "ok" and {p["project_id"] for p in outcome.result["passages"]} == {world.b.id}
    assert tools.NOTICE_SEARCH_FAILED in outcome.notices
    assert any("Acervo A" in warning for warning in outcome.result["warnings"])


# -- search_passages: falhas viram resultado de erro (5.1.5) ---------------------------------------------------


@pytest.mark.parametrize("code", ["search_unavailable", "search_busy", "project_archived"])
def test_search_failures_become_error_results_with_the_search_failed_notice(world, monkeypatch, code):
    async def refuse(self, project_id, request):
        raise ApiError(code)

    monkeypatch.setattr(search_service.SearchService, "search", refuse)
    conversation, message_id = conv(world, world.a.id)
    outcome = world.search(conversation, message_id, query="CPF-2024")
    assert outcome.outcome == "failed" and outcome.result["error"]["code"] == code
    assert outcome.result["error"]["message"] and outcome.notices == (tools.NOTICE_SEARCH_FAILED,)


def test_both_search_parts_down_is_search_unavailable_and_an_archived_project_is_refused(world):
    world.rpc.embed_error = "not_connected"
    world.store.inject_failure("search_index_text", errors.DatabaseUnavailableError("banco fora"))
    conversation, message_id = conv(world, world.a.id)
    outcome = world.search(conversation, message_id, query="CPF-2024")
    assert outcome.result["error"]["code"] == "search_unavailable"
    closing = run(world.store.create_project("Fechando"))
    archived_conversation, archived_message = conv(world, closing.id)
    run(world.store.archive_project(closing.id))  # a conversa já existia quando o projeto foi arquivado
    refused = world.search(archived_conversation, archived_message, query="arquivado")
    assert refused.result["error"]["code"] == "project_archived" and refused.outcome == "failed"


def test_database_failure_while_recording_passages_is_an_error_result_not_an_exception(world):
    conversation, message_id = conv(world, world.a.id)
    world.store.inject_failure("record_passages", errors.DatabaseUnavailableError("banco fora"))
    outcome = world.search(conversation, message_id, query="CPF-2024")
    assert outcome.result["error"]["code"] == "database_unavailable" and outcome.notices == (tools.NOTICE_SEARCH_FAILED,)
    assert run(world.store.list_passages(conversation.id)) == []  # nada foi registrado nem enviado ao modelo


# -- get_collection_stats (5.1.3) ----------------------------------------------------------------------------


def test_stats_repeat_the_stored_counts_per_project_without_derived_numbers(world):
    conversation, _ = conv(world, world.a.id)
    result = world.stats(conversation).result
    [entry] = result["projects"]
    assert set(entry) == {"project_id", "project_name", "index", "conversion"}
    assert (entry["project_id"], entry["project_name"]) == (world.a.id, "Acervo A")
    assert set(entry["index"]) == {"counts", "searchable_chunks"}
    assert set(entry["index"]["counts"]) == {"total", "eligible", "indexed", "failed", "pending", "in_progress",
                                             "outdated", "not_eligible", "absent"}
    assert entry["index"]["counts"]["total"] == 3 and entry["index"]["counts"]["indexed"] == 2
    assert entry["index"]["searchable_chunks"] == 4
    assert list(entry["conversion"]) == list(DOCUMENT_STATUSES)
    assert entry["conversion"]["succeeded"] == 3 and entry["conversion"]["not_processed"] == 0
    assert sum(entry["conversion"].values()) == 3
    json.dumps(result)


def test_stats_in_all_scope_list_active_projects_only_and_project_id_restricts(world):
    conversation, _ = conv(world, None)
    projects = world.stats(conversation).result["projects"]
    assert [p["project_id"] for p in projects] == [world.a.id, world.b.id]
    [only_b] = world.stats(conversation, project_id=world.b.id).result["projects"]
    assert only_b["index"]["counts"]["indexed"] == 1
    assert world.stats(conversation, project_id=world.c.id).result["error"]["code"] == "out_of_scope"
    project_conversation, _ = conv(world, world.a.id)
    assert world.stats(project_conversation, project_id=world.b.id).result["error"]["code"] == "out_of_scope"


def test_stats_database_failure_is_an_error_result(world):
    world.store.inject_failure("list_index_documents", errors.DatabaseUnavailableError("banco fora"))
    conversation, _ = conv(world, world.a.id)
    outcome = world.stats(conversation)
    assert outcome.outcome == "failed" and outcome.result["error"]["code"] == "database_unavailable"


# -- get_neighbor_passage (5.1.4) ----------------------------------------------------------------------------


def test_neighbor_returns_the_adjacent_passage_with_its_own_ref_and_reports_the_extremes(world):
    conversation, message_id = conv(world, world.a.id)
    found = world.search(conversation, message_id, query="CPF-2024", limit=1).result["passages"][0]
    assert found["document_name"] == "contrato.pdf" and "CPF-2024" in found["text"]  # ordinal 0
    before = world.neighbor(conversation, message_id, ref=found["ref"], direction="previous")
    assert before.result == {"found": False, "reason": "start_of_document"}
    after = world.neighbor(conversation, message_id, ref=found["ref"], direction="next")
    assert after.outcome == "ok" and after.result["found"] is True
    second = after.result["passage"]
    assert set(second) == PASSAGE_KEYS and second["ref"] != found["ref"] and second["document_id"] == found["document_id"]
    assert second["text"] == "Anexo com a tabela de preços."
    last = world.neighbor(conversation, message_id, ref=world.neighbor(
        conversation, message_id, ref=second["ref"], direction="next").result["passage"]["ref"], direction="next")
    assert last.result == {"found": False, "reason": "end_of_document"}
    back = world.neighbor(conversation, message_id, ref=second["ref"], direction="previous")
    assert back.result["passage"]["ref"] == found["ref"]  # o mesmo trecho reaproveita a `ref`
    assert {p.ref for p in run(world.store.list_passages(conversation.id))} == {1, 2, 3}


def test_neighbor_unknown_ref_or_ref_of_another_conversation_is_an_error_result(world):
    conversation, message_id = conv(world, world.a.id)
    other, other_message = conv(world, world.a.id)
    seen = world.search(other, other_message, query="CPF-2024", limit=1).result["passages"][0]["ref"]
    for ref in (999, seen):
        outcome = world.neighbor(conversation, message_id, ref=ref, direction="next")
        assert outcome.is_error and outcome.result["error"]["code"] == "invalid_arguments"
        assert "ref" in outcome.result["error"]["message"]


def test_neighbor_of_a_replaced_version_says_so(world, monkeypatch):
    conversation, message_id = conv(world, world.a.id)
    ref = world.search(conversation, message_id, query="CPF-2024", limit=1).result["passages"][0]["ref"]

    async def gone(self, run_id):
        raise errors.IndexRunNotFoundError("sumiu")

    async def nothing(self, run_id, ordinal, direction):
        return None

    monkeypatch.setattr("fake_store.FakeStoreSession.get_index_run", gone)
    monkeypatch.setattr("fake_store.FakeStoreSession.get_neighbor_chunk", nothing)
    outcome = world.neighbor(conversation, message_id, ref=ref, direction="next")
    assert outcome.result == {"found": False, "reason": "version_replaced"}


def test_read_tools_never_create_jobs_or_proposals(world):
    conversation, message_id = conv(world, world.a.id)
    world.search(conversation, message_id, query="CPF-2024")
    world.stats(conversation)
    assert run(world.store.list_proposals(conversation.id)) == []
    assert run(world.store.list_open_jobs(world.a.id)) == []
