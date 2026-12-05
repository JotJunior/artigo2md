"""Tratamento dos eventos da fila (`api/consumer.py`, tarefa 7.4; FR-013 a FR-017, FR-025, S-02)."""
from __future__ import annotations

import asyncio
import copy
import logging
from pathlib import Path

import pytest

from artigo2md.api.consumer import MAX_TEXT_CHARS, OUTSIDE_DATA_DIR_SUMMARY, EventHandler, TransientStoreError
from artigo2md.api.deps import Services
from artigo2md.api.settings import ApiSettings
from artigo2md.jobqueue import schema
from artigo2md.store import errors as se
from fake_store import FakeStore
from queue_support import report

HOST = "/host/data"


def run(coro):
    return asyncio.run(coro)


class World:
    def __init__(self, tmp_path: Path):
        env = {"ARTIGO2MD_DATA_DIR_HOST": HOST, "ARTIGO2MD_DATA_DIR_MOUNT": str(tmp_path)}
        self.settings = ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))
        self.store = FakeStore()
        self.services = Services(self.settings, store=self.store)
        self.handler = EventHandler(self.services)

    def handle(self, event):
        body = event if isinstance(event, (bytes, bytearray)) else schema.encode(event)
        return run(self.handler.handle(body))

    def make_job(self, *, start=False, name="P", path="/Users/a/x.pdf"):
        async def go():
            project = await self.store.create_project(name)
            source = await self.store.add_source(project.id, "folder", "in_place", "/Users/a")
            document, _ = await self.store.add_document(project.id, source.id, path)
            job = await self.store.create_job(document.id, "auto")
            if start:
                job = await self.store.start_job(job.id)
            return job

        return run(go())

    def job(self, job_id):
        return run(self.store.get_job(job_id))

    def events(self, project_id):
        return run(self.store.list_events(project_id=project_id, limit=500))


@pytest.fixture()
def world(tmp_path):
    return World(tmp_path)


def result_event(job, *, path=f"{HOST}/1/a.md", attempts=None, engine="docling"):
    data = copy.deepcopy(report())
    if attempts is not None:
        data["attempts"] = attempts
    data["engine"] = engine
    return schema.build_result(str(job.id), 1, path, engine, data)


QUALITY = {"score": 80.0, "accepted": True, "tables_found": 1, "tables_expected": 1, "chars_per_page": 450.0,
           "issues": ["aviso"]}
LOW = {**QUALITY, "score": 30.0, "accepted": False, "issues": ["ruim"]}


# ── progress ────────────────────────────────────────────────────────────────────
def test_progress_starts_a_pending_job_and_is_idempotent_afterwards(world):
    job = world.make_job()
    first = world.handle(schema.build_progress(str(job.id), 1, "Convertendo"))
    assert first.applied and first.job_started is True
    assert world.job(job.id).status == "running"
    before = len(world.events(job.project_id))
    second = world.handle(schema.build_progress(str(job.id), 1, "Convertendo de novo"))
    assert second.applied and second.job_started is False
    assert len(world.events(job.project_id)) == before  # nada novo no histórico


# ── result ──────────────────────────────────────────────────────────────────────
def test_result_records_attempts_in_order_and_completes_with_the_winner_quality(world):
    job = world.make_job(start=True)
    attempts = [
        {"engine": "docling", "seconds": 1.5, "quality": LOW, "error": None},
        {"engine": "pymupdf", "seconds": 0.5, "quality": None, "error": "falhou"},
        {"engine": "markitdown", "seconds": 2.0, "quality": QUALITY, "error": None},
    ]
    outcome = world.handle(result_event(job, attempts=attempts, engine="markitdown"))
    assert outcome.applied
    assert world.job(job.id).status == "succeeded"
    stored = run(world.store.list_attempts(job.id))
    assert [(a.position, a.engine) for a in stored] == [(1, "docling"), (2, "pymupdf"), (3, "markitdown")]
    result = run(world.store.get_result(job.id))
    assert result.engine == "markitdown" and result.quality.score == 80.0 and result.markdown_path == f"{HOST}/1/a.md"


def test_result_on_a_pending_job_starts_it_in_the_same_transaction(world):
    job = world.make_job()
    assert world.handle(result_event(job)).applied
    final = world.job(job.id)
    assert final.status == "succeeded" and final.started_at is not None


def test_duplicate_result_is_discarded_without_error_and_changes_nothing(world, caplog):
    job = world.make_job(start=True)
    assert world.handle(result_event(job)).applied
    attempts = len(run(world.store.list_attempts(job.id)))
    with caplog.at_level(logging.INFO, logger="artigo2md.api"):
        again = world.handle(result_event(job))
    assert again.action == "discarded" and again.reason == "job-final"
    assert len(run(world.store.list_attempts(job.id))) == attempts
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]  # descarte não é falha da API


@pytest.mark.parametrize(
    "path", [f"{HOST}/../etc/passwd", "/etc/passwd", f"{HOST}-outro/1/a.md", "relativo/a.md", f"{HOST}/1/\0.md"]
)
def test_result_with_markdown_path_outside_the_data_dir_fails_the_job_without_storing_the_path(world, path, caplog):
    job = world.make_job(start=True)
    with caplog.at_level(logging.DEBUG, logger="artigo2md.api"):
        outcome = world.handle(result_event(job, path=path))
    assert outcome.applied and outcome.reason == "resultado-recusado"
    final = world.job(job.id)
    assert final.status == "failed"
    assert final.error_summary == OUTSIDE_DATA_DIR_SUMMARY  # diagnóstico do descompasso (2.3.1), texto fixo
    assert "--data-dir" in final.error_summary and "ARTIGO2MD_DATA_DIR" in final.error_summary
    assert "--data-dir do worker" in caplog.text and f"Job {job.id}" in caplog.text
    assert run(world.store.get_result(job.id)) is None
    assert run(world.store.list_attempts(job.id)) == []
    for text in [final.error_summary, caplog.text, *[e.message for e in world.events(job.project_id)]]:
        assert "passwd" not in text and "relativo" not in text


def test_result_without_data_dir_configuration_fails_the_job_with_a_clear_reason(tmp_path):
    settings = ApiSettings.from_env({}, Path("/nonexistent-cwd-for-tests"))
    store = FakeStore()
    handler = EventHandler(Services(settings, store=store))

    async def go():
        project = await store.create_project("P")
        source = await store.add_source(project.id, "folder", "in_place", "/Users/a")
        document, _ = await store.add_document(project.id, source.id, "/Users/a/x.pdf")
        job = await store.start_job((await store.create_job(document.id, "auto")).id)
        await handler.handle(schema.encode(result_event(job)))
        return await store.get_job(job.id)

    final = run(go())
    assert final.status == "failed" and "ARTIGO2MD_DATA_DIR" in final.error_summary
    assert "não está configurada" in final.error_summary  # outra causa, outro texto: não é o descompasso


def test_result_without_quality_for_the_winning_engine_is_discarded_and_leaves_the_job_running(world):
    job = world.make_job(start=True)
    attempts = [{"engine": "docling", "seconds": 1.0, "quality": None, "error": "falhou"}]
    outcome = world.handle(result_event(job, attempts=attempts))
    assert outcome.reason == "resultado-sem-qualidade"
    assert world.job(job.id).status == "running"
    assert run(world.store.list_attempts(job.id)) == []


def test_result_with_out_of_domain_values_rolls_back_everything(world):
    job = world.make_job()  # pending: o start_job e as tentativas gravadas antes do erro também voltam
    bad = {**QUALITY, "score": 1000.0}
    attempts = [
        {"engine": "pymupdf", "seconds": 1.0, "quality": None, "error": "falhou"},
        {"engine": "docling", "seconds": 1.0, "quality": bad, "error": None},
    ]
    outcome = world.handle(result_event(job, attempts=attempts))
    assert outcome.action == "discarded" and outcome.reason == "fora-do-contrato"
    assert world.job(job.id).status == "pending"
    assert run(world.store.list_attempts(job.id)) == []


# ── error ───────────────────────────────────────────────────────────────────────
def test_transient_error_keeps_the_job_running_and_writes_no_history(world):
    job = world.make_job(start=True)
    before = len(world.events(job.project_id))
    event = schema.build_error(str(job.id), 1, "conversion_failed", "Motor falhou", True, 3)
    outcome = world.handle(event)
    assert outcome.applied and outcome.reason == "error-passageiro"
    assert world.job(job.id).status == "running"
    assert len(world.events(job.project_id)) == before


def test_definitive_error_fails_the_job_with_the_reason_as_summary(world):
    job = world.make_job()
    event = schema.build_error(str(job.id), 3, "invalid_pdf", "O PDF está protegido por senha.", False, 3)
    outcome = world.handle(event)
    assert outcome.applied and outcome.reason == "error-definitivo"
    final = world.job(job.id)
    assert final.status == "failed" and final.error_summary == "O PDF está protegido por senha."
    assert any("Conversão falhou" in e.message for e in world.events(job.project_id))


def test_free_text_is_truncated_to_2000_characters(world):
    job = world.make_job(start=True)
    event = schema.build_error(str(job.id), 3, "invalid_pdf", "x" * 5000, False, 3)
    world.handle(event)
    assert len(world.job(job.id).error_summary) == MAX_TEXT_CHARS


# ── descartes ───────────────────────────────────────────────────────────────────
def test_unknown_fields_in_a_valid_event_are_ignored(world):
    job = world.make_job()
    event = schema.build_progress(str(job.id), 1, "ok")
    event["campo_novo"] = {"qualquer": 1}
    assert world.handle(event).applied
    assert world.job(job.id).status == "running"


@pytest.mark.parametrize(
    "body, reason",
    [
        (b"nao e json", "fora-do-contrato"),
        (b"[]", "fora-do-contrato"),
        (b'{"type": "job"}', "fora-do-contrato"),
        (b"x" * (schema.MAX_EVENT_BYTES + 1), "corpo-grande"),
        (b'{"a":' * (schema.MAX_JSON_DEPTH + 2) + b"1" + b"}" * (schema.MAX_JSON_DEPTH + 2), "json-profundo"),
    ],
)
def test_malformed_bodies_are_discarded_without_logging_the_body(world, body, reason, caplog):
    with caplog.at_level(logging.DEBUG, logger="artigo2md.api"):
        outcome = world.handle(body)
    assert outcome.action == "discarded" and outcome.reason == reason
    assert "nao e json" not in caplog.text and "xxxx" not in caplog.text
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_unsupported_schema_version_is_discarded(world):
    job = world.make_job()
    event = schema.build_progress(str(job.id), 1, "ok")
    event["schema_version"] = 2
    assert world.handle(event).reason == "versao-nao-suportada"
    assert world.job(job.id).status == "pending"


@pytest.mark.parametrize("job_id", ["999", "0", "007", "1.5", "abc", "-1", "٣", "9" * 30])
def test_event_for_a_nonexistent_or_invalid_job_id_is_discarded(world, job_id):
    outcome = world.handle(schema.build_progress(job_id, 1, "ok"))
    assert outcome.action == "discarded" and outcome.reason in ("job-inexistente", "fora-do-contrato")


def test_events_of_final_jobs_are_discarded_and_change_nothing(world):
    job = world.make_job(start=True)
    run(world.store.cancel_job(job.id, "Cancelado."))
    before = len(world.events(job.project_id))
    for event in (
        schema.build_progress(str(job.id), 1, "tarde"),
        result_event(job),
        schema.build_error(str(job.id), 1, "invalid_pdf", "tarde", False, 3),
    ):
        assert world.handle(event).reason == "job-final"
    assert world.job(job.id).status == "cancelled"
    assert len(world.events(job.project_id)) == before


@pytest.mark.parametrize("operation", ["start_job", "fail_job"])
def test_job_that_became_final_during_handling_is_discarded_as_repeated_notification(world, caplog, operation):
    """FR-016: cancelamento entre `_open` e a transição do job = notificação repetida, descarte informativo sem erro."""
    job = world.make_job()
    world.store.inject_failure(operation, se.InvalidJobTransitionError("O job já está final."))
    event = (
        schema.build_progress(str(job.id), 1, "ok")
        if operation == "start_job"
        else schema.build_error(str(job.id), 1, "invalid_pdf", "falhou", False, 3)
    )
    with caplog.at_level(logging.INFO, logger="artigo2md.api"):
        outcome = world.handle(event)
    assert outcome.action == "discarded" and outcome.reason == "job-final"
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert world.job(job.id).status == "pending"  # a transação foi desfeita por inteiro


def test_event_of_a_deleted_project_is_discarded(world):
    job = world.make_job()
    run(world.store.delete_project(job.project_id))
    assert world.handle(schema.build_progress(str(job.id), 1, "ok")).reason == "job-inexistente"


# ── banco fora ──────────────────────────────────────────────────────────────────
def test_database_down_raises_transient_error_and_the_same_event_works_after_recovery(world):
    job = world.make_job()
    world.store.inject_failure("get_job", se.DatabaseUnavailableError("fora"), times=2)
    event = schema.build_progress(str(job.id), 1, "ok")
    for _ in range(2):
        with pytest.raises(TransientStoreError):
            world.handle(event)
    assert world.job(job.id).status == "pending"
    assert world.handle(event).applied
    assert world.job(job.id).status == "running"


def test_unexpected_failure_is_logged_without_details_and_discarded(world, caplog):
    job = world.make_job()
    world.store.inject_failure("get_job", RuntimeError("senha=segredo"), times=1)
    with caplog.at_level(logging.DEBUG, logger="artigo2md.api"):
        outcome = world.handle(schema.build_progress(str(job.id), 1, "ok"))
    assert outcome.reason == "erro-inesperado"
    assert "segredo" not in caplog.text


# ── page_map no evento `result` (page-provenance, 5.2) ──────────────────────────────────────────────────
def _page_map(**over):
    base = {
        "format_version": 1, "status": "present", "page_count": 2,
        "entries": [
            {"start": 26, "end": 121, "pages": [1], "kind": "content", "source": "engine"},
            {"start": 147, "end": 147, "pages": [2], "kind": "empty_page", "source": "fallback"},
        ],
        "unlocated_pages": [], "warnings": [],
    }
    base.update(over)
    return base


def _with_map(job, page_map, **kw):
    event = result_event(job, **kw)
    event["page_map"] = page_map
    return event


def test_result_with_valid_page_map_is_stored_with_entries_in_order(world):
    job = world.make_job(start=True)
    outcome = world.handle(_with_map(job, _page_map(warnings=["aviso do mapa"])))
    assert outcome.applied and world.job(job.id).status == "succeeded"
    result = run(world.store.get_result(job.id))
    assert result.page_map_status == "present"
    assert [(e.start, e.end, e.pages, e.kind, e.source) for e in result.page_map.entries] == [
        (26, 121, (1,), "content", "engine"), (147, 147, (2,), "empty_page", "fallback")]
    assert result.page_map.page_count == 2 and result.page_map_warnings == ("aviso do mapa",)
    assert result.warnings == result.quality.issues  # os avisos de qualidade seguem à parte dos do mapa


def test_redelivered_result_with_page_map_does_not_duplicate_anything(world):
    job = world.make_job(start=True)
    event = _with_map(job, _page_map())
    assert world.handle(event).applied
    again = world.handle(event)
    assert not again.applied and again.reason == "job-final"
    result = run(world.store.get_result(job.id))
    assert len(result.page_map.entries) == 2
    kinds = [e.event_type for e in world.events(job.project_id)]
    assert kinds.count("job_succeeded") == 1


def test_result_from_an_old_worker_without_the_field_is_stored_with_null_status(world):
    job = world.make_job(start=True)
    event = result_event(job)
    assert "page_map" not in event
    assert world.handle(event).applied
    result = run(world.store.get_result(job.id))
    assert result.page_map_status is None and result.page_map is None and result.page_map_warnings == ()


@pytest.mark.parametrize("mutate", [
    lambda m: m.update(page_count=3),  # diferente de report.analysis.pages (2)
    lambda m: m["entries"][0].update(pages=[9]),
    lambda m: m["entries"].reverse(),
    lambda m: m.update(format_version=7),
    lambda m: m.update(entries="lixo"),
    lambda m: m["entries"][0].update(start=200, end=100),
])
def test_invalid_page_map_is_stored_as_unavailable_and_the_job_result_is_kept(world, mutate):
    job = world.make_job(start=True)
    page_map = _page_map()
    mutate(page_map)
    assert world.handle(_with_map(job, page_map)).applied
    assert world.job(job.id).status == "succeeded"
    result = run(world.store.get_result(job.id))
    assert result.page_map_status == "unavailable" and result.page_map is None
    assert len(result.page_map_warnings) == 1
    assert result.page_map_warnings[0].startswith("Mapa de páginas recebido do worker é inválido")
    assert "lixo" not in result.page_map_warnings[0] and "9]" not in result.page_map_warnings[0]


def test_page_map_over_the_numeric_limits_becomes_unavailable_with_the_fixed_warning(world):
    job = world.make_job(start=True)
    assert world.handle(_with_map(job, _page_map(warnings=["a"] * (schema.MAX_PAGE_MAP_WARNINGS + 1)))).applied
    result = run(world.store.get_result(job.id))
    assert result.page_map_status == "unavailable"
    assert result.page_map_warnings == (schema.WARN_LIMITS,)
    assert result.warnings == result.quality.issues


def test_page_map_warnings_are_truncated_and_cleaned(world):
    job = world.make_job(start=True)
    long = "x" * (MAX_TEXT_CHARS + 500)
    assert world.handle(_with_map(job, _page_map(warnings=[long, "a\x00b"]))).applied
    result = run(world.store.get_result(job.id))
    assert all(len(w) <= MAX_TEXT_CHARS for w in result.page_map_warnings)
    assert result.page_map_warnings[1] == "ab"


def test_unavailable_page_map_from_the_worker_is_kept_with_its_warnings(world):
    job = world.make_job(start=True)
    unavailable = schema.unavailable_page_map(2, "O mapa de páginas não foi gerado por uma falha interna.")
    assert world.handle(_with_map(job, unavailable)).applied
    result = run(world.store.get_result(job.id))
    assert result.page_map_status == "unavailable" and result.page_map is None
    assert result.page_map_warnings == ("O mapa de páginas não foi gerado por uma falha interna.",)


def test_event_with_page_map_above_the_old_16k_limit_is_accepted_up_to_max_event_bytes(world):
    job = world.make_job(start=True)
    entries = [{"start": 10 * i, "end": 10 * i + 5, "pages": [1], "kind": "content", "source": "engine"}
               for i in range(1000)]
    event = _with_map(job, _page_map(entries=entries, page_count=2, unlocated_pages=[2]))
    assert schema.MAX_BODY_BYTES < len(schema.encode(event)) < schema.MAX_EVENT_BYTES
    assert world.handle(event).applied
    assert len(run(world.store.get_result(job.id)).page_map.entries) == 1000


def test_database_refusal_of_the_map_keeps_the_job_result(world):
    job = world.make_job(start=True)
    world.store._state.fail_page_map_write = True
    assert world.handle(_with_map(job, _page_map())).applied
    assert world.job(job.id).status == "succeeded"
    result = run(world.store.get_result(job.id))
    assert result.page_map_status == "unavailable" and result.page_map is None


def test_events_with_a_page_map_can_pass_the_16k_limit_of_a_previous_api_so_the_api_goes_first(world):
    """Caracteriza o risco de implantação (dec-023; tarefa 5.4.3): uma API anterior descartava eventos acima de
    `MAX_BODY_BYTES` (16384). Com mapa grande o evento passa disso; por isso a API é atualizada antes do worker."""
    job = world.make_job(start=True)
    entries = [{"start": 10 * i, "end": 10 * i + 5, "pages": [1], "kind": "content", "source": "engine"}
               for i in range(400)]
    big = _with_map(job, _page_map(entries=entries, unlocated_pages=[2]))
    assert len(schema.encode(big)) > schema.MAX_BODY_BYTES == 16384  # a API anterior o descartaria
    assert world.handle(big).applied  # a API nova (limite `MAX_EVENT_BYTES`) o grava


def test_old_worker_event_is_valid_for_the_new_api(world):
    job = world.make_job(start=True)
    event = result_event(job)  # sem `page_map`: exatamente o evento de um worker anterior
    assert "page_map" not in event and len(schema.encode(event)) <= schema.MAX_BODY_BYTES
    assert world.handle(event).applied


def test_result_does_not_touch_the_index_without_the_full_load_confirmation(world):
    """Gancho de indexação automática (FR-036, tarefa 8.8): sem carga completa confirmada o resultado é gravado como
    sempre e nenhum pedido de indexar é criado; os testes de tests/test_api_index_auto.py cobrem o resto."""
    job = world.make_job(start=True)
    outcome = world.handle(_with_map(job, _page_map()))
    assert outcome.applied and world.job(job.id).status == "succeeded"
    assert world.store._state.index_requests == {} and world.store._state.index_runs == {}
