"""Migração `0006_chat.sql` (parte estática) e modelos do assistente (chat-engine, tarefas 2.1 e 2.2).

Sem banco: confere o SQL empacotado contra as constantes de `store/models.py` e as validações de `__post_init__`.
A parte contra o Postgres real está em tests/test_store_chat_migration_integration.py (`ARTIGO2MD_DB_TESTS=1`).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from artigo2md.store import errors, migrator, models

MIGRATIONS_DIR = Path(migrator.__file__).parent / "migrations"
SQL_0006 = (MIGRATIONS_DIR / "0006_chat.sql").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def _in_lists(sql: str) -> dict[str, tuple[str, ...]]:
    """`CONSTRAINT <nome> CHECK (... <col> IN ('a', 'b'))` (em uma ou várias linhas) -> valores literais."""
    found: dict[str, tuple[str, ...]] = {}
    pattern = r"CONSTRAINT (\w+)\s+CHECK \(\s*(?:\w+ IS NULL OR )?\w+ IN \(([^)]*)\)"
    for match in re.finditer(pattern, sql):
        found[match.group(1)] = tuple(re.findall(r"'([^']*)'", match.group(2)))
    return found


def test_migration_0006_follows_0005_and_is_contiguous():
    names = [m.name for m in migrator.known_migrations()]
    assert names[5] == "0006_chat.sql"


def test_migration_0006_declares_the_six_tables_and_nothing_else_is_altered():
    for table in (
        "chat_conversations", "chat_messages", "chat_passages", "chat_citations", "chat_tool_calls", "chat_proposals",
    ):
        assert f"CREATE TABLE {table} (" in SQL_0006, table
    # Aditiva: nenhuma tabela anterior é alterada, apagada ou esvaziada.
    assert not re.search(r"(?m)^(ALTER TABLE|DROP |TRUNCATE|DELETE FROM|UPDATE )", SQL_0006)
    created = set(re.findall(r"CREATE TABLE (\w+)", SQL_0006))
    assert created == {
        "chat_conversations", "chat_messages", "chat_passages", "chat_citations", "chat_tool_calls", "chat_proposals",
    }


def test_migration_0006_enumerated_checks_match_the_model_constants():
    lists = _in_lists(SQL_0006)
    assert lists["chat_conversations_mode_check"] == models.CHAT_MODES
    assert lists["chat_messages_role_check"] == models.CHAT_ROLES
    assert lists["chat_messages_status_check"] == models.CHAT_MESSAGE_STATUSES
    assert lists["chat_messages_provider_check"] == models.ASSISTANT_PROVIDERS
    assert lists["chat_messages_cost_status_check"] == models.CHAT_COST_STATUSES
    assert lists["chat_passages_page_kind_check"] == models.CHUNK_PAGE_KINDS
    assert lists["chat_citations_status_check"] == models.CHAT_CITATION_STATUSES
    assert lists["chat_tool_calls_outcome_check"] == models.CHAT_TOOL_OUTCOMES
    assert lists["chat_proposals_kind_check"] == models.PROPOSAL_KINDS
    assert lists["chat_proposals_engine_check"] == models.REQUESTED_ENGINES
    assert lists["chat_proposals_status_check"] == models.PROPOSAL_STATUSES


def test_migration_0006_limits_agree_with_the_constants():
    assert f"BETWEEN 1 AND {models.MAX_CHAT_TITLE_CHARS}" in SQL_0006
    assert f"BETWEEN 1 AND {models.MAX_PROPOSAL_REASON_CHARS}" in SQL_0006
    assert set(models.FINAL_CHAT_MESSAGE_STATUSES) | {"generating"} == set(models.CHAT_MESSAGE_STATUSES)
    assert models.CHAT_DOCUMENT_STATES == ("current", "changed", "absent", "deleted")


def test_migration_0006_one_generating_per_conversation_and_page_check_pattern():
    assert (
        "CREATE UNIQUE INDEX chat_messages_one_generating_per_conversation ON chat_messages (conversation_id)\n"
        "    WHERE status = 'generating';"
    ) in SQL_0006
    # Mesmo padrão de `chunks_pages_check` da 0005 (páginas nunca deduzidas).
    pages = SQL_0006[SQL_0006.index("chat_passages_pages_check") :]
    pages = pages[: pages.index("),\n    --")]
    for needle in ("page_kind = 'page'", "page_kind = 'range'", "page_kind = 'unknown'", "page_end > page_start"):
        assert needle in pages


def test_migration_0006_cascades_and_passages_have_no_foreign_key_to_chunks_or_documents():
    assert "project_id  bigint REFERENCES projects (id) ON DELETE CASCADE" in SQL_0006
    assert "job_id           bigint REFERENCES jobs (id) ON DELETE SET NULL" in SQL_0006
    passages = SQL_0006[SQL_0006.index("CREATE TABLE chat_passages (") :]
    passages = passages[: passages.index("CREATE INDEX chat_passages_message_idx")]
    assert "REFERENCES chunks" not in passages and "REFERENCES documents" not in passages
    proposals = SQL_0006[SQL_0006.index("CREATE TABLE chat_proposals (") :]
    assert "REFERENCES documents" not in proposals


def test_migration_0006_creates_no_retention_policy_or_size_limit():
    """Pendência humana security CHK019: nenhuma política de retenção, limite de tamanho ou criptografia aqui."""
    body = "\n".join(line for line in SQL_0006.splitlines() if not line.lstrip().startswith("--"))
    for forbidden in ("expires", "retention", "ttl", "pgcrypto", "encrypt", "max_messages", "max_size"):
        assert forbidden not in body.lower(), forbidden


# --- Modelos ------------------------------------------------------------------------------------------------


def _message(**overrides):
    base = dict(
        id=1, conversation_id=1, role="assistant", content="oi", status="completed", status_reason=None,
        error_message=None, provider="anthropic", model="claude-haiku-5-5", finish_reason=None,
        provider_finish_reason=None, usage=None, cost_status=None, cost_amount_usd=None, cost_calls=None,
        annotations=None, notices=[], tool_rounds=0, created_at=NOW, finished_at=NOW,
    )
    base.update(overrides)
    return models.ChatMessage(**base)


def test_chat_message_rejects_invalid_combinations():
    assert _message().status == "completed"
    with pytest.raises(errors.StoreValidationError):
        _message(role="system")
    with pytest.raises(errors.StoreValidationError):
        _message(status="done")
    with pytest.raises(errors.StoreValidationError):
        _message(role="user", status="generating")
    with pytest.raises(errors.StoreValidationError):
        _message(provider="openai")
    with pytest.raises(errors.StoreValidationError):
        _message(cost_status="free")
    with pytest.raises(errors.StoreValidationError):
        _message(cost_status="unknown", cost_amount_usd=Decimal("0.1"))
    assert _message(cost_status="computed", cost_amount_usd=Decimal("0.1")).cost_amount_usd == Decimal("0.1")


def test_conversation_rejects_unknown_mode_and_project_name_without_project():
    ok = models.Conversation(id=1, project_id=None, title="t", mode="read_only", created_at=NOW, updated_at=NOW)
    assert ok.mode == "read_only"
    with pytest.raises(errors.StoreValidationError):
        models.Conversation(id=1, project_id=None, title="t", mode="admin", created_at=NOW, updated_at=NOW)
    with pytest.raises(errors.StoreValidationError):
        models.Conversation(
            id=1, project_id=None, title="t", mode="full", created_at=NOW, updated_at=NOW, project_name="x"
        )


def _passage(**overrides):
    base = dict(
        id=1, conversation_id=1, ref=1, chunk_id=9, run_id=3, ordinal=0, project_id=1, project_name="p",
        document_id=2, document_name="a.pdf", page_kind="page", page_start=4, page_end=4, text="t",
        outdated=False, document_absent=False, source_message_id=5, retrieved_at=NOW,
    )
    base.update(overrides)
    return models.RetrievedPassage(**base)


def test_retrieved_passage_never_carries_pages_when_unknown():
    assert _passage().document_state is None
    assert _passage(page_kind="unknown", page_start=None, page_end=None).page_start is None
    with pytest.raises(errors.StoreValidationError):
        _passage(page_kind="unknown")  # página desconhecida com número: nunca deduzida (FR-017)
    with pytest.raises(errors.StoreValidationError):
        _passage(page_start=None)
    with pytest.raises(errors.StoreValidationError):
        _passage(document_state="gone")
    for state in models.CHAT_DOCUMENT_STATES:
        assert _passage(document_state=state).document_state == state


def test_citation_input_requires_passage_exactly_when_verified():
    assert models.CitationInput(ref=1, passage_id=7, status="verified", span_start=0, span_end=7).ref == 1
    assert models.CitationInput(ref=99, passage_id=None, status="unverified", span_start=3, span_end=12).passage_id is None
    assert models.CitationInput(ref=0, passage_id=None, status="unverified", span_start=3, span_end=12).ref == 0
    for bad in (
        dict(ref=1, passage_id=None, status="verified", span_start=0, span_end=7),
        dict(ref=1, passage_id=7, status="unverified", span_start=0, span_end=7),
        dict(ref=-1, passage_id=None, status="unverified", span_start=0, span_end=7),
        dict(ref=2**31, passage_id=None, status="unverified", span_start=0, span_end=7),
        dict(ref=1, passage_id=None, status="unverified", span_start=7, span_end=7),
        dict(ref=1, passage_id=None, status="unverified", span_start=-1, span_end=7),
        dict(ref=1, passage_id=None, status="maybe", span_start=0, span_end=7),
    ):
        with pytest.raises(errors.StoreValidationError):
            models.CitationInput(**bad)


def test_citation_requires_passage_exactly_when_verified():
    models.Citation(id=1, message_id=1, ref=1, status="unverified", span_start=0, span_end=5)
    models.Citation(id=1, message_id=1, ref=1, status="verified", span_start=0, span_end=5, passage=_passage())
    with pytest.raises(errors.StoreValidationError):
        models.Citation(id=1, message_id=1, ref=1, status="verified", span_start=0, span_end=5)


def test_tool_invocation_and_proposal_reject_values_outside_the_lists():
    base = dict(
        id=1, message_id=1, round=1, call_id="c", name="search_passages", arguments={}, outcome="ok", result=None,
        truncated=False, created_at=NOW,
    )
    assert models.ToolInvocation(**base).outcome == "ok"
    with pytest.raises(errors.StoreValidationError):
        models.ToolInvocation(**{**base, "outcome": "fine"})
    proposal = dict(
        id=1, conversation_id=1, message_id=2, kind="convert", document_id=3, document_name="a.pdf", project_id=1,
        engine="auto", reason="r", status="pending", job_id=None, failure_code=None, failure_message=None,
        created_at=NOW, decided_at=None,
    )
    assert models.ActionProposal(**proposal).status == "pending"
    for field, value in (("kind", "delete"), ("engine", "gpt"), ("status", "done")):
        with pytest.raises(errors.StoreValidationError):
            models.ActionProposal(**{**proposal, field: value})


def test_passage_input_validates_ids_and_flags():
    assert models.PassageInput(chunk_id=3).outdated is False
    with pytest.raises(errors.StoreValidationError):
        models.PassageInput(chunk_id=0)
    with pytest.raises(errors.StoreValidationError):
        models.PassageInput(chunk_id=True)
    with pytest.raises(errors.StoreValidationError):
        models.PassageInput(chunk_id=1, outdated="sim")


def test_new_errors_have_the_expected_hierarchy():
    assert issubclass(errors.ConversationNotFoundError, errors.StoreNotFoundError)
    assert issubclass(errors.ChatMessageNotFoundError, errors.StoreNotFoundError)
    assert issubclass(errors.ProposalNotFoundError, errors.StoreNotFoundError)
    assert issubclass(errors.GenerationActiveError, errors.StoreRuleError)
    assert issubclass(errors.ProposalStateError, errors.StoreRuleError)
    assert issubclass(errors.ChatMessageStateError, errors.StoreRuleError)
    assert issubclass(errors.ProjectArchivedError, errors.StoreRuleError)
    assert not issubclass(errors.GenerationActiveError, errors.StoreNotFoundError)
