"""Serviço de indexação de um documento (`api/index_service.py`; document-index, tarefa 8.3).

`FakeStore` (paridade com o repositório conferida em tests/test_fake_store_parity.py) e corretor AMQP falso: sem
banco, sem rede e sem modelo. O Markdown vive numa pasta de dados temporária lida pela abertura confinada da API.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_amqp import FakeBroker
from fake_store import FakeStore
from index_support import QUALITY, project_with_source

from artigo2md.api.deps import Services
from artigo2md.api.errors import ApiError
from artigo2md.api.index_broker import IndexBatchPublisher
from artigo2md.api.index_service import (
    BATCH_SIZE,
    ERROR_MARKDOWN_UNREADABLE,
    ERROR_PAGE_MAP_MISMATCH,
    ERROR_QUEUE_UNAVAILABLE,
    MESSAGE_MARKDOWN_UNREADABLE,
    STATUS_EXISTING,
    STATUS_FAILED,
    STATUS_INDEXED_EMPTY,
    STATUS_NOT_ELIGIBLE,
    STATUS_STARTED,
    IndexService,
    batch_count_for,
)
from artigo2md.api.settings import DATA_DIR_HOST_VAR, DATA_DIR_MOUNT_VAR, ApiSettings
from artigo2md.embedding import contract, topology as index_topology
from artigo2md.store.models import PageMapEntryRecord, PageMapRecord

HOST = "/Users/teste/dados"


def wait_for(predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class World:
    """Pasta de dados, loja falsa, corretor falso, serviços e um projeto com fonte."""

    def __init__(self, tmp_path: Path, with_broker: bool = True) -> None:
        self.mount = tmp_path / "mount"
        self.mount.mkdir()
        settings = ApiSettings.from_env(
            {DATA_DIR_HOST_VAR: HOST, DATA_DIR_MOUNT_VAR: str(self.mount)}, tmp_path
        )
        self.store = FakeStore(index_scope="real")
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
        self.service = IndexService(self.services)
        self.project, self.source = asyncio.run(project_with_source(self.store, "Acervo"))
        self.request = asyncio.run(self.store.create_index_request(self.project.id, "document", 1))

    def close(self) -> None:
        if self.publisher is not None:
            self.publisher.stop()

    async def document(self, name: str, pages: list[str] | None, *, raw: str | None = None, entries=None,
                       page_map: str = "present", write: bool = True):
        """Documento com resultado vigente. `pages`: corpo de cada página (vazio = página sem texto)."""
        document, _ = await self.store.add_document(self.project.id, self.source.id, f"/pdfs/{name}.pdf")
        job = await self.store.create_job(document.id, "auto")
        await self.store.start_job(job.id)
        markdown, built = "", []
        for number, body in enumerate(pages or [], 1):
            markdown += f"<!-- artigo2md:page={number} -->\n"
            start = len(markdown)
            markdown += body
            built.append(PageMapEntryRecord(
                start, len(markdown), (number,), "content" if body else "empty_page", "engine"
            ))
            markdown += "\n"
        if raw is not None:
            markdown = raw
        if write:
            (self.mount / "saida").mkdir(exist_ok=True)
            (self.mount / "saida" / f"{name}.md").write_bytes(markdown.encode("utf-8"))
        given = {
            "present": PageMapRecord("present", max(len(pages or []), 1), tuple(entries or built), (), ()),
            "unavailable": PageMapRecord("unavailable", warnings=("sem mapa",)),
            "none": None,
        }[page_map]
        await self.store.complete_job(job.id, f"{HOST}/saida/{name}.md", "docling", QUALITY, "ok", page_map=given)
        return document

    def start(self, document):
        return asyncio.run(self.service.start_document(document.id, self.request.id))


@pytest.fixture()
def world(tmp_path):
    created = World(tmp_path)
    yield created
    created.close()


def queued_batches(world):
    return [contract.parse_index_batch(m.body) for m in world.broker.peek(index_topology.QUEUE_EMBED)]


# ── documento apto ──────────────────────────────────────────────────────────────
def test_eligible_document_opens_a_run_writes_chunks_without_vectors_and_publishes_every_batch(world):
    document = asyncio.run(world.document("longo", ["palavra " * 9000, "fecho do artigo"]))
    outcome = world.start(document)
    assert outcome.status == STATUS_STARTED and outcome.run.status == "running"
    run = asyncio.run(world.store.get_index_run(outcome.run.id))
    chunks = asyncio.run(world.store.list_index_chunks(run.id))
    assert run.chunk_count == len(chunks) > BATCH_SIZE
    assert run.batch_count == batch_count_for(len(chunks)) == 2
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    assert chunks[0].page_kind == "page" and (chunks[0].page_start, chunks[0].page_end) == (1, 1)
    assert (chunks[-1].page_start, chunks[-1].page_end) == (2, 2)
    batches = queued_batches(world)
    assert [b.batch_index for b in batches] == [0, 1] and {b.batch_count for b in batches} == {2}
    assert len(batches[0].chunks) == BATCH_SIZE
    assert sum(len(b.chunks) for b in batches) == len(chunks)
    assert {b.run_id for b in batches} == {run.id} and {b.run_nonce for b in batches} == {run.run_nonce}
    model = asyncio.run(world.services.get_embedding_model())
    assert (batches[0].model.name, batches[0].model.revision, batches[0].model.dimension) == (
        model.name, model.revision, model.dimension)
    assert all(c.embedding is None for c in world.store._state.chunks.values())  # gravados sem vetor


def test_run_nonce_has_at_least_128_bits_and_is_new_for_each_run(world):
    first = world.start(asyncio.run(world.document("a", ["um texto curto"])))
    second = world.start(asyncio.run(world.document("b", ["outro texto curto"])))
    assert len(first.run.run_nonce) >= 22 and first.run.run_nonce != second.run.run_nonce
    assert contract.RUN_NONCE_RE.match(first.run.run_nonce)


# ── documento sem aptidão ───────────────────────────────────────────────────────
@pytest.mark.parametrize(("page_map", "reason"), [("none", "no_page_map"), ("unavailable", "page_map_unavailable")])
def test_document_without_a_usable_page_map_is_not_indexed_and_says_why(world, page_map, reason):
    document = asyncio.run(world.document("sem-mapa", ["texto"], page_map=page_map))
    outcome = world.start(document)
    assert (outcome.status, outcome.reason, outcome.run) == (STATUS_NOT_ELIGIBLE, reason, None)
    assert world.store._state.index_runs == {} and world.broker.depth(index_topology.QUEUE_EMBED) == 0


def test_document_without_a_result_is_not_eligible_and_nothing_is_read(world):
    document, _ = asyncio.run(world.store.add_document(world.project.id, world.source.id, "/pdfs/novo.pdf"))
    outcome = world.start(document)
    assert (outcome.status, outcome.reason) == (STATUS_NOT_ELIGIBLE, "no_result")


def test_missing_document_is_not_found(world):
    from artigo2md.store.errors import DocumentNotFoundError

    with pytest.raises(DocumentNotFoundError):
        asyncio.run(world.service.start_document(999999, world.request.id))


# ── Markdown ilegível e mapa que não confere ────────────────────────────────────
def test_unreadable_markdown_fails_the_run_with_a_fixed_message_and_no_internal_path(world):
    document = asyncio.run(world.document("sumiu", ["texto"], write=False))
    outcome = world.start(document)
    assert (outcome.status, outcome.reason) == (STATUS_FAILED, ERROR_MARKDOWN_UNREADABLE)
    run = asyncio.run(world.store.get_index_run(outcome.run.id))
    assert (run.status, run.error_code, run.error_message) == ("failed", "markdown_unreadable", MESSAGE_MARKDOWN_UNREADABLE)
    assert HOST not in run.error_message and "/" not in run.error_message
    assert run.chunk_count == 0 and world.broker.depth(index_topology.QUEUE_EMBED) == 0
    events = asyncio.run(world.store.list_events(document_id=document.id))
    assert [e.event_type for e in events if e.event_type.startswith("index_")] == ["index_failed"]


def test_markdown_that_is_not_utf8_or_has_nul_is_unreadable(world, tmp_path):
    bad = asyncio.run(world.document("binario", ["x"], write=False))
    (world.mount / "saida").mkdir(exist_ok=True)
    (world.mount / "saida" / "binario.md").write_bytes(b"\xff\xfe\x00 nao e utf-8")
    assert world.start(bad).reason == ERROR_MARKDOWN_UNREADABLE
    with_nul = asyncio.run(world.document("nul", ["texto"], raw="<!-- artigo2md:page=1 -->\ntexto\x00 com nul\n"))
    outcome = world.start(with_nul)
    assert (outcome.status, outcome.reason) == (STATUS_FAILED, ERROR_MARKDOWN_UNREADABLE)


def test_map_entry_outside_the_text_leaves_a_partial_document_and_fails_instead_of_indexing_half(world):
    entries = [PageMapEntryRecord(0, 999999, (1,), "content", "engine")]
    document = asyncio.run(world.document("fora", ["texto curto"], entries=entries))
    outcome = world.start(document)
    assert (outcome.status, outcome.reason) == (STATUS_FAILED, ERROR_PAGE_MAP_MISMATCH)
    assert world.store._state.chunks == {} and world.broker.depth(index_topology.QUEUE_EMBED) == 0


def test_text_outside_every_map_entry_fails_as_mismatch(world):
    entries = [PageMapEntryRecord(26, 31, (1,), "content", "engine")]  # só o começo do texto
    document = asyncio.run(world.document("lacuna", ["texto curto e depois mais texto"], entries=entries))
    assert world.start(document).reason == ERROR_PAGE_MAP_MISMATCH


def test_invalid_page_is_indexed_without_inventing_a_page_number(world):
    entries = [PageMapEntryRecord(26, 37, (99,), "content", "engine")]  # a página 99 não existe num mapa de 1 página
    document = asyncio.run(world.document("pag-invalida", ["texto curto"], entries=entries))
    outcome = world.start(document)
    assert outcome.status == STATUS_STARTED
    chunk = asyncio.run(world.store.list_index_chunks(outcome.run.id))[0]
    assert (chunk.page_kind, chunk.page_start, chunk.page_end) == ("unknown", None, None)


# ── serialização por documento (FR-010) ─────────────────────────────────────────
def test_second_request_returns_the_existing_run_without_a_new_run_or_new_batches(world):
    document = asyncio.run(world.document("dup", ["texto para indexar"]))
    first = world.start(document)
    sent = len(world.broker.publish_log)
    second = world.start(document)
    assert (second.status, second.run.id) == (STATUS_EXISTING, first.run.id)
    assert len(world.broker.publish_log) == sent and len(world.store._state.index_runs) == 1


def test_simultaneous_requests_open_a_single_run(world):
    document = asyncio.run(world.document("corrida", ["texto para indexar"]))

    async def both():
        return await asyncio.gather(
            world.service.start_document(document.id, world.request.id),
            world.service.start_document(document.id, world.request.id),
        )

    a, b = asyncio.run(both())
    assert a.run.id == b.run.id and sorted([a.status, b.status]) == [STATUS_EXISTING, STATUS_STARTED]
    assert len(world.store._state.index_runs) == 1


def test_a_request_that_loses_the_race_at_open_time_gets_the_winning_run(world):
    document = asyncio.run(world.document("perdeu", ["texto para indexar"]))
    winner = world.start(document)
    real = world.store.get_open_index_run
    calls = []

    async def blind_first_time(document_id):
        calls.append(document_id)
        return None if len(calls) == 1 else await real(document_id)

    world.store.get_open_index_run = blind_first_time  # a 1ª consulta ainda não via a run do outro pedido
    loser = world.start(document)
    assert (loser.status, loser.run.id) == (STATUS_EXISTING, winner.run.id)


# ── zero trechos ────────────────────────────────────────────────────────────────
def test_document_without_searchable_text_is_indexed_at_once_with_zero_chunks_and_zero_batches(world):
    document = asyncio.run(world.document("vazio", [""]))
    outcome = world.start(document)
    assert outcome.status == STATUS_INDEXED_EMPTY
    run = asyncio.run(world.store.get_index_run(outcome.run.id))
    assert (run.status, run.chunk_count, run.batch_count) == ("succeeded", 0, 0)
    assert asyncio.run(world.store.get_index_document(document.id)).active_run_id == run.id
    assert world.broker.depth(index_topology.QUEUE_EMBED) == 0
    events = asyncio.run(world.store.list_events(document_id=document.id))
    assert "index_succeeded" in [e.event_type for e in events]
    model = asyncio.run(world.services.get_embedding_model())
    states = asyncio.run(world.store.list_index_documents(world.project.id, model.id))
    assert [(s.state, s.searchable_chunks) for s in states if s.document_id == document.id] == [("indexed", 0)]


# ── fila de indexação fora ──────────────────────────────────────────────────────
def test_queue_failure_marks_the_run_failed_and_answers_503_without_leaving_it_pending(tmp_path):
    world = World(tmp_path, with_broker=False)
    document = asyncio.run(world.document("sem-fila", ["texto para indexar"]))
    with pytest.raises(ApiError) as caught:
        world.start(document)
    assert (caught.value.code, caught.value.status) == ("index_queue_unavailable", 503)
    (run,) = world.store._state.index_runs.values()
    assert (run.status, run.error_code) == ("failed", ERROR_QUEUE_UNAVAILABLE)
    assert world.store._state.chunks == {}  # trechos parciais descartados
    assert asyncio.run(world.store.get_open_index_run(document.id)) is None  # a nova tentativa está liberada
    events = asyncio.run(world.store.list_events(document_id=document.id))
    assert [e.event_type for e in events if e.event_type.startswith("index_")] == ["index_failed"]
