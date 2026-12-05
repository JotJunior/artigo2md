"""Testes SEM banco do repositório do índice (feature document-index, tarefa 4.4; FR-009, FR-018, FR-021, FR-040).

O SQL em si é verificado contra o Postgres em tests/test_index_store_integration.py; aqui o banco é o dublê
roteirizado de tests/test_store_repository_unit.py, que registra as chamadas.
"""
from __future__ import annotations

import asyncio
import dataclasses
import re
from datetime import datetime, timezone
from pathlib import Path

import asyncpg
import pytest
from test_store_repository_unit import _Boom, _Script, _session

from artigo2md.store import errors, models, repository
from artigo2md.store.models import ChunkInput
from artigo2md.store.repository import StoreSession, _translate, vector_text

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
MIGRATION = (Path(repository.__file__).parent / "migrations" / "0005_document_index.sql").read_text(encoding="utf-8")
VECTOR = [0.0] * 768
CHUNK = ChunkInput(0, "page", 1, 1, 0, 5, "texto", "texto")


def _run(coro):
    return asyncio.run(coro)


def _run_row(status="running", **extra):
    row = {
        "id": 7, "project_id": 1, "document_id": 2, "request_id": 3, "job_id": 4, "embedding_model_id": 5,
        "status": status, "batch_count": 1, "chunk_count": 2, "attempts": 0, "error_code": None,
        "error_message": None, "requested_at": NOW, "started_at": None, "finished_at": None,
        "run_nonce": "segredo-da-run",
    }
    row.update(extra)
    return row


# --- Constantes x SQL ----------------------------------------------------------------------------------------


def _checks() -> dict[str, tuple[str, ...]]:
    found = {}
    for match in re.finditer(r"CONSTRAINT (\w+)\s+CHECK \((\w+) IN \(([^)]*)\)\)", MIGRATION):
        found[match.group(1)] = tuple(re.findall(r"'([^']*)'", match.group(3)))
    return found


def test_enumerated_constants_match_the_migration_checks():
    checks = _checks()
    assert checks["index_requests_kind_check"] == models.INDEX_REQUEST_KINDS
    assert checks["index_runs_status_check"] == models.INDEX_RUN_STATUSES
    assert checks["chunks_page_kind_check"] == models.CHUNK_PAGE_KINDS
    assert checks["index_removal_confirmations_operation_check"] == models.REMOVAL_OPERATIONS
    assert checks["index_removals_operation_check"] == models.INDEX_REMOVAL_OPERATIONS
    assert checks["index_removals_origin_check"] == models.INDEX_ORIGINS
    assert checks["project_deletion_audit_origin_check"] == models.INDEX_ORIGINS
    assert "vector(768)" in MIGRATION and models.EMBEDDING_DIMENSION == 768


def test_document_states_follow_the_documented_precedence_and_cover_every_category():
    assert models.INDEX_DOCUMENT_STATES == (
        "absent", "not_eligible", "in_progress", "failed", "outdated", "indexed", "pending"
    )
    assert models.NOT_ELIGIBLE_REASONS == ("no_result", "no_page_map", "page_map_unavailable")


# --- Modelos ---------------------------------------------------------------------------------------------------


def test_secrets_stay_out_of_the_repr_of_runs_and_confirmations():
    run = repository._row_to_index_run(_run_row())
    assert "segredo-da-run" not in repr(run) and run.run_nonce == "segredo-da-run"
    confirmation = models.IndexRemovalConfirmation(1, 1, "delete_index", 2, 3, NOW, NOW, None, b"hash-secreto")
    assert "hash-secreto" not in repr(confirmation) and "b'hash" not in repr(confirmation)


def test_deletion_audit_has_only_ids_counts_origin_and_instant():
    names = {f.name for f in dataclasses.fields(models.ProjectDeletionAudit)}
    assert names == {"id", "project_id", "documents_count", "chunks_count", "origin", "removed_at"}
    removal_names = {f.name for f in dataclasses.fields(models.IndexRemoval)}
    assert not removal_names & {"name", "path", "token", "token_sha256", "text"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"ordinal": -1}, {"ordinal": True}, {"page_kind": "paginas"}, {"page_kind": "page", "page_end": 2},
        {"page_kind": "page", "page_start": 0, "page_end": 0}, {"page_kind": "page", "page_start": None},
        {"page_kind": "range", "page_start": 2, "page_end": 2}, {"page_kind": "range", "page_start": 3, "page_end": 2},
        {"page_kind": "unknown"}, {"char_start": -1}, {"char_end": 0}, {"text": "  "}, {"text": "a\x00b"},
        {"text": 5}, {"search_text": None},
    ],
)
def test_chunk_input_repeats_the_database_checks(kwargs):
    base = {"ordinal": 0, "page_kind": "page", "page_start": 1, "page_end": 1, "char_start": 0, "char_end": 5,
            "text": "t", "search_text": "t"}
    with pytest.raises(errors.StoreValidationError):
        ChunkInput(**{**base, **kwargs})


def test_chunk_input_accepts_each_valid_page_shape_and_an_empty_search_text():
    ChunkInput(0, "page", 3, 3, 0, 1, "a", "")
    ChunkInput(1, "range", 3, 5, 0, 1, "a", "a")
    ChunkInput(2, "unknown", None, None, 0, 1, "a", "a")


def test_vector_text_formats_for_the_cast_and_refuses_bad_values():
    assert vector_text([0.5] + [0] * 767, "x").startswith("[0.5,0.0,")
    assert vector_text(VECTOR, "x").count(",") == 767
    for bad in ([0.0] * 767, [0.0] * 769, [float("nan")] + [0.0] * 767, [float("inf")] + [0.0] * 767,
                [True] + [0.0] * 767, ["1"] * 768, "texto", b"bytes", None, 5):
        with pytest.raises(errors.StoreValidationError):
            vector_text(bad, "x")


# --- Validação antes de qualquer SQL --------------------------------------------------------------------------

_INVALID = {
    "modelo nome vazio": lambda s: s.register_embedding_model(" ", "r"),
    "modelo revisao nao texto": lambda s: s.register_embedding_model("n", None),
    "modelo dimensao": lambda s: s.register_embedding_model("n", "r", 384),
    "modelo dimensao bool": lambda s: s.register_embedding_model("n", "r", True),
    "pedido kind": lambda s: s.create_index_request(1, "tudo", 1),
    "pedido contagem negativa": lambda s: s.create_index_request(1, "sample", -1),
    "pedido contagem bool": lambda s: s.create_index_request(1, "sample", True),
    "pedido projeto": lambda s: s.create_index_request(0, "sample", 1),
    "run nonce vazio": lambda s: s.open_index_run(1, 1, 1, 1, "  "),
    "run contagem negativa": lambda s: s.open_index_run(1, 1, 1, 1, "n", chunk_count=-1),
    "run ids": lambda s: s.open_index_run(0, 1, 1, 1, "n"),
    "get run id": lambda s: s.get_index_run(-1),
    "trechos vazios": lambda s: s.add_index_chunks(1, []),
    "trechos tipo": lambda s: s.add_index_chunks(1, [{"ordinal": 0}]),
    "trechos texto": lambda s: s.add_index_chunks(1, "abc"),
    "vetores vazios": lambda s: s.write_index_vectors(1, []),
    "vetor tamanho": lambda s: s.write_index_vectors(1, [(0, [0.0] * 3)]),
    "vetor par": lambda s: s.write_index_vectors(1, [[0, VECTOR]]),
    "vetor ordinal negativo": lambda s: s.write_index_vectors(1, [(-1, VECTOR)]),
    "vetor ordinal repetido": lambda s: s.write_index_vectors(1, [(0, VECTOR), (0, VECTOR)]),
    "start id": lambda s: s.start_index_run(0),
    "fail codigo vazio": lambda s: s.fail_index_run(1, " ", "Falhou."),
    "fail mensagem vazia": lambda s: s.fail_index_run(1, "x", ""),
    "cancel id": lambda s: s.cancel_index_run(True),
    "complete id": lambda s: s.complete_index_run(None),
    "ausente nao bool": lambda s: s.set_index_document_absent(1, "sim"),
    "get index document id": lambda s: s.get_index_document(0),
    "list chunks id": lambda s: s.list_index_chunks(0),
    "lista estado": lambda s: s.list_index_documents(1, 1, state="quase"),
    "lista limite": lambda s: s.list_index_documents(1, 1, limit=501),
    "lista limite zero": lambda s: s.list_index_documents(1, 1, limit=0),
    "lista offset": lambda s: s.list_index_documents(1, 1, offset=-1),
    "lista modelo": lambda s: s.list_index_documents(1, 0),
    "status projeto": lambda s: s.get_index_status(0, 1),
    "busca vazia": lambda s: s.search_index_text(1, "   ", 1),
    "busca longa": lambda s: s.search_index_text(1, "x" * 1001, 1),
    "busca nao texto": lambda s: s.search_index_text(1, None, 1),
    "busca com nulo": lambda s: s.search_index_text(1, "a\x00b", 1),
    "busca limite": lambda s: s.search_index_text(1, "ok", 1, limit=51),
    "busca limite zero": lambda s: s.search_index_text(1, "ok", 1, limit=0),
    "busca vetorial tamanho": lambda s: s.search_index_vector(1, [0.0], 1),
    "busca vetorial nan": lambda s: s.search_index_vector(1, [float("nan")] * 768, 1),
    "busca vetorial limite": lambda s: s.search_index_vector(1, VECTOR, 1, limit=51),
}


@pytest.mark.parametrize("label", list(_INVALID))
def test_invalid_input_is_refused_before_any_sql(label):
    with pytest.raises(errors.StoreValidationError):
        _run(_INVALID[label](StoreSession(_Boom())))


def test_search_query_boundaries_are_accepted_after_stripping():
    for text in ("a", " " + "x" * 1000 + " "):
        session, db = _session(("fetch", []), ("fetchval", 1))
        assert _run(session.search_index_text(1, text, 1)) == []
        assert db.calls[0][2][1] == text.strip() and len(db.calls[0][2][1]) <= 1000


# --- SQL parametrizado e ordem das operações ------------------------------------------------------------------


def test_user_query_text_is_only_ever_a_positional_parameter():
    hostile = "'; DROP TABLE chunks; --"
    session, db = _session(("fetch", []), ("fetchval", 1))
    _run(session.search_index_text(1, hostile, 9))
    method, sql, args = db.calls[0]
    assert hostile not in sql and "DROP" not in sql
    assert args == (1, hostile, 9, 50, None) and "websearch_to_tsquery('simple', $2)" in sql  # $5 = filtro de documentos
    assert "active_run_id = c.run_id" in sql and "embedding_model_id = $3" in sql and "ORDER BY" in sql


def test_vector_search_sets_the_iterative_scan_first_and_casts_the_text_vector():
    session, db = _session(("execute", "SET"), ("fetch", []), ("fetchval", 1))
    _run(session.search_index_vector(1, VECTOR, 9))
    assert db.calls[0][1] == "SET LOCAL hnsw.iterative_scan = relaxed_order"
    sql = db.calls[1][1]
    assert "$1::vector" in sql and "c.project_id = $2" in sql and "c.embedding_model_id = $3" in sql
    assert "active_run_id = c.run_id" in sql and sql.rstrip().endswith("ORDER BY cand.distance, cand.id")
    assert db.calls[1][2][0] == vector_text(VECTOR, "x") and db.calls[1][2][3] == 50


def test_complete_run_swaps_the_pointer_before_deleting_the_previous_chunks_in_one_session():
    session, db = _session(
        ("fetchrow", _run_row()),
        ("fetchrow", {"total": 2, "embedded": 2}),
        ("execute", "INSERT 0 1"),
        ("fetchval", 6),
        ("fetchrow", _run_row("succeeded", finished_at=NOW)),
        ("execute", "UPDATE 1"),
        ("fetch", [{"id": 1}, {"id": 2}]),
        ("fetchrow", None),  # fechamento do pedido (`_close_request_if_done`): nada a fechar
    )
    swap = _run(session.complete_index_run(7))
    assert db.calls[0][1].startswith("SELECT * FROM index_runs") and "FOR UPDATE" in db.calls[0][1]
    assert "UPDATE index_runs SET status = 'succeeded'" in db.calls[4][1]
    assert "UPDATE index_documents SET active_run_id" in db.calls[5][1]
    assert db.calls[6][1].startswith("DELETE FROM chunks WHERE run_id = $1") and db.calls[6][2] == (6,)
    assert (swap.replaced_run_id, swap.removed_chunks, swap.run.status) == (6, 2, "succeeded")
    assert db.calls[7][1].startswith("UPDATE index_requests r SET finished_at") and db.calls[7][2] == (3,)


def test_complete_run_keeps_the_first_index_without_deleting_anything():
    session, db = _session(
        ("fetchrow", _run_row()), ("fetchrow", {"total": 2, "embedded": 2}), ("execute", "INSERT 0 1"), ("fetchval", None), ("fetchrow", _run_row("succeeded")), ("execute", "UPDATE 1"),
        ("fetchrow", None),  # fechamento do pedido
    )
    swap = _run(session.complete_index_run(7))
    assert (swap.replaced_run_id, swap.removed_chunks) == (None, 0) and len(db.calls) == 7
    assert not any(call[1].startswith("DELETE FROM chunks") for call in db.calls)


@pytest.mark.parametrize("counts", [{"total": 1, "embedded": 1}, {"total": 2, "embedded": 1}])
def test_complete_run_refuses_missing_chunks_or_missing_vectors_and_changes_nothing(counts):
    session, db = _session(("fetchrow", _run_row(chunk_count=2)), ("fetchrow", counts))
    with pytest.raises(errors.IndexRunIncompleteError):
        _run(session.complete_index_run(7))
    assert len(db.calls) == 2  # parou antes de qualquer UPDATE


def test_complete_run_refuses_a_run_that_is_not_running_and_a_missing_one():
    session, _ = _session(("fetchrow", _run_row("pending")))
    with pytest.raises(errors.InvalidIndexRunTransitionError, match="'pending'"):
        _run(session.complete_index_run(7))
    session, _ = _session(("fetchrow", None))
    with pytest.raises(errors.IndexRunNotFoundError):
        _run(session.complete_index_run(7))


def test_fail_and_cancel_distinguish_missing_from_final_and_drop_partial_chunks():
    session, db = _session(
        ("fetchrow", _run_row("failed", error_code="x")), ("execute", "DELETE 2"), ("fetchrow", {"id": 3})
    )
    assert _run(session.fail_index_run(7, " x ", "Falhou.")).status == "failed"
    assert db.calls[0][2] == (7, "x", "Falhou.") and db.calls[1][1] == "DELETE FROM chunks WHERE run_id = $1"
    assert db.calls[2][1].startswith("UPDATE index_requests r SET finished_at") and db.calls[2][2] == (3,)
    session, _ = _session(("fetchrow", None), ("fetchval", "succeeded"))
    with pytest.raises(errors.InvalidIndexRunTransitionError, match="'succeeded' e não pode passar para 'cancelled'"):
        _run(session.cancel_index_run(7))
    session, _ = _session(("fetchrow", None), ("fetchval", None))
    with pytest.raises(errors.IndexRunNotFoundError):
        _run(session.start_index_run(7))


def test_writes_to_a_final_run_are_refused_before_touching_chunks():
    session, db = _session(("fetchrow", _run_row("succeeded")))
    with pytest.raises(errors.InvalidIndexRunTransitionError, match="não aceita novas gravações"):
        _run(session.write_index_vectors(7, [(0, VECTOR)]))
    session, _ = _session(("fetchrow", _run_row("failed")))
    with pytest.raises(errors.InvalidIndexRunTransitionError):
        _run(session.add_index_chunks(7, [CHUNK]))
    assert "FOR SHARE" in db.calls[0][1]


def test_a_chunk_ordinal_beyond_the_planned_total_is_refused_before_the_insert():
    session, db = _session(("fetchrow", _run_row("pending", chunk_count=1)))
    with pytest.raises(errors.StoreValidationError, match="excede"):
        _run(session.add_index_chunks(7, [dataclasses.replace(CHUNK, ordinal=1)]))
    assert len(db.calls) == 1


def test_open_run_with_an_existing_open_run_raises_the_rule_error_and_other_refusals_have_own_messages():
    session, _ = _session(
        ("fetchrow", {"id": 2, "project_id": 1}), ("fetchval", 1), ("fetchval", 1), ("fetchval", 1), ("fetchrow", None)
    )
    with pytest.raises(errors.ActiveIndexRunExistsError):
        _run(session.open_index_run(3, 2, 4, 5, "n", 2, 1))
    session, _ = _session(("fetchrow", None))
    with pytest.raises(errors.DocumentNotFoundError):
        _run(session.open_index_run(3, 2, 4, 5, "n"))
    for step, message in ((0, "pedido"), (1, "job"), (2, "modelo")):
        responses = [("fetchrow", {"id": 2, "project_id": 1})] + [("fetchval", 1 if i < step else None) for i in range(step + 1)]
        session, _ = _session(*responses)
        with pytest.raises(errors.StoreValidationError, match=message):
            _run(session.open_index_run(3, 2, 4, 5, "n"))


def test_status_counts_come_from_the_stored_categories_and_keep_the_invariant():
    def row(state, reason=None, chunks=0):
        return {
            "document_id": 1, "project_id": 1, "state": state, "reason": reason, "active_run_id": None,
            "searchable_chunks": chunks, "last_run_id": None, "last_run_status": None, "last_error_code": None,
            "last_error_message": None, "last_finished_at": None, "last_attempts": 0,
            "path": "/a/x.pdf", "active_job_id": None, "stale_active": False,
        }

    rows = [row("indexed", chunks=4), row("indexed"), row("failed"), row("pending"), row("in_progress"),
            row("outdated", chunks=2), row("not_eligible", "no_result"), row("not_eligible", "no_page_map"),
            row("absent")]
    session, _ = _session(("fetch", rows))
    status = _run(session.get_index_status(1, 5))
    assert (status.total, status.eligible, status.not_eligible, status.absent) == (9, 6, 2, 1)
    assert status.eligible == status.indexed + status.failed + status.pending + status.in_progress + status.outdated
    assert (status.not_eligible_no_result, status.not_eligible_no_page_map) == (1, 1) and status.searchable_chunks == 6


def test_the_active_run_unique_index_maps_to_the_rule_error_without_server_text():
    exc = asyncpg.UniqueViolationError("DETAIL: Key (document_id)=(2) already exists")
    exc.constraint_name = "index_runs_one_active_per_document"
    translated = _translate(exc)
    assert type(translated) is errors.ActiveIndexRunExistsError and "DETAIL" not in str(translated)


def test_new_operations_are_exposed_on_store_and_session_and_the_fake_script_is_shared():
    new = ("register_embedding_model", "create_index_request", "open_index_run", "add_index_chunks",
           "write_index_vectors", "complete_index_run", "search_index_text", "search_index_vector",
           "list_index_documents", "get_index_status")
    for name in new:
        assert name in repository._OPERATIONS
        assert callable(getattr(repository.Store, name)) and callable(getattr(StoreSession, name))
    assert isinstance(_Script(), _Script)
