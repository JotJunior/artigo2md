"""Indexação automática ao fim da conversão (document-index, tarefa 8.8; FR-036, US7 cenário 6; block-002, block-010).

Mesmo padrão de tests/test_api_consumer.py (`EventHandler` com `FakeStore`) e do corretor falso do índice.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_amqp import FakeBroker
from fake_store import FakeStore
from test_api_consumer import HOST, _page_map, _with_map
from test_index_service import wait_for

from artigo2md.api.consumer import EventHandler
from artigo2md.api.deps import Services
from artigo2md.api.index_broker import IndexBatchPublisher
from artigo2md.api.settings import ApiSettings
from artigo2md.jobqueue import schema

MARKDOWN = "<!-- artigo2md:page=1 -->\n" + "x" * 95 + "\n<!-- artigo2md:page=2 -->"


class AutoWorld:
    def __init__(self, tmp_path: Path, *, with_broker: bool = True, scope: str = "real") -> None:
        self.mount = tmp_path
        (tmp_path / "1").mkdir()
        (tmp_path / "1" / "a.md").write_text(MARKDOWN, encoding="utf-8")
        settings = ApiSettings.from_env(
            {"ARTIGO2MD_DATA_DIR_HOST": HOST, "ARTIGO2MD_DATA_DIR_MOUNT": str(tmp_path)}, Path("/nonexistent-cwd")
        )
        self.store = FakeStore(index_scope=scope)
        self.broker = FakeBroker()
        self.publisher = None
        if with_broker:
            self.publisher = IndexBatchPublisher(
                SimpleNamespace(), connect=lambda s: self.broker.connection(), backoff_start=0.01,
                backoff_max=0.05, poll=0.02,
            )
            self.publisher.start()
            assert wait_for(lambda: self.publisher.connected)
        self.services = Services(settings, store=self.store, index_broker=self.publisher)
        self.handler = EventHandler(self.services)
        self.project = asyncio.run(self.store.create_project("Acervo"))
        self.source = asyncio.run(self.store.add_source(self.project.id, "folder", "in_place", "/Users/a"))

    def close(self) -> None:
        if self.publisher is not None:
            self.publisher.stop()

    def job(self, name: str = "/Users/a/x.pdf"):
        async def go():
            document, _ = await self.store.add_document(self.project.id, self.source.id, name)
            job = await self.store.create_job(document.id, "auto")
            return await self.store.start_job(job.id)

        return asyncio.run(go())

    def convert(self, job, *, page_map=True):
        event = _with_map(job, _page_map()) if page_map else __import__("test_api_consumer").result_event(job)
        return asyncio.run(self.handler.handle(schema.encode(event)))

    def confirm(self, *, auto_index: bool | None = None) -> None:
        asyncio.run(self.store.update_index_settings(self.project.id, confirm_full_load=True, auto_index=auto_index))

    def runs(self) -> list:
        return list(self.store._state.index_runs.values())

    def requests(self) -> list:
        return list(self.store._state.index_requests.values())


@pytest.fixture
def world(tmp_path):
    instance = AutoWorld(tmp_path)
    yield instance
    instance.close()


def test_before_the_full_load_confirmation_the_document_only_becomes_eligible(world):
    outcome = world.convert(world.job())
    assert outcome.applied and world.runs() == [] and world.requests() == []
    states = asyncio.run(world.store.list_index_documents(
        world.project.id, asyncio.run(world.services.get_embedding_model()).id))
    assert [s.state for s in states] == ["pending"]


def test_after_the_confirmation_the_converted_document_enters_the_index_queue_by_itself(world):
    world.confirm()
    job = world.job()
    outcome = world.convert(job)
    assert outcome.applied
    [request] = world.requests()
    assert request.kind == "auto" and request.document_count == 1
    [run] = world.runs()
    assert run.document_id == job.document_id and run.request_id == request.id and run.job_id == job.id
    assert run.status in ("pending", "running") and world.broker.queues  # lote publicado


def test_auto_index_turned_off_per_project_does_nothing_and_turning_it_on_again_resumes(world):
    world.confirm(auto_index=False)
    world.convert(world.job("/Users/a/1.pdf"))
    assert world.runs() == [] and world.requests() == []
    asyncio.run(world.store.update_index_settings(world.project.id, auto_index=True))
    second = world.job("/Users/a/2.pdf")
    world.convert(second)
    assert [r.document_id for r in world.runs()] == [second.document_id]


def test_failures_of_the_index_never_fail_or_repeat_the_conversion(world, caplog):
    world.confirm()
    world.store.inject_failure("create_index_request", RuntimeError("falha do índice"))
    job = world.job()
    with caplog.at_level(logging.WARNING, logger="artigo2md.api"):
        outcome = world.convert(job)
    assert outcome.applied and outcome.reason == "resultado"
    assert asyncio.run(world.store.get_job(job.id)).status == "succeeded"  # conversão gravada
    assert world.runs() == []
    assert "RuntimeError" in caplog.text and "falha do índice" not in caplog.text


def test_database_down_during_the_auto_step_is_swallowed_too(world):
    from artigo2md.store.errors import DatabaseUnavailableError

    world.confirm()
    world.store.inject_failure("get_index_settings", DatabaseUnavailableError("fora"))
    outcome = world.convert(world.job())
    assert outcome.applied and world.runs() == []


def test_markdown_unreadable_fails_only_the_index_run_and_the_conversion_stands(world, tmp_path):
    world.confirm()
    (tmp_path / "1" / "a.md").unlink()
    job = world.job()
    outcome = world.convert(job)
    assert outcome.applied and asyncio.run(world.store.get_job(job.id)).status == "succeeded"
    [run] = world.runs()
    assert run.status == "failed" and run.error_code == "markdown_unreadable"
    assert world.requests()[0].finished_at is not None


def test_result_without_page_map_is_not_indexed_and_leaves_no_open_request(world):
    world.confirm()
    outcome = world.convert(world.job(), page_map=False)
    assert outcome.applied and world.runs() == []
    assert all(r.finished_at is not None for r in world.requests())


@pytest.mark.parametrize("case", ["sem-fila", "teste"])
def test_no_index_queue_or_a_test_marked_database_do_nothing(tmp_path, case):
    world = AutoWorld(tmp_path, with_broker=case != "sem-fila", scope="test" if case == "teste" else "real")
    try:
        world.confirm()
        outcome = world.convert(world.job())
        assert outcome.applied and world.runs() == [] and world.requests() == []
    finally:
        world.close()


def test_archived_project_never_reaches_the_auto_index(world):
    """Arquivar cancela os jobs abertos: o resultado que chega depois é descartado e nada é indexado (block-010);
    a checagem de arquivado no gancho cobre o caso de arquivar entre a gravação e o gancho."""
    world.confirm()
    job = world.job()
    asyncio.run(world.store.archive_project(world.project.id))
    outcome = world.convert(job)
    assert not outcome.applied and world.runs() == [] and world.requests() == []
