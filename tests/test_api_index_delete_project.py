"""`DELETE /v1/projects/{id}` passa pela trava quando há índice (document-index, tarefa 10.4; FR-027, FR-028, FR-031;
US5 cenários 6, 9 e 12; block-008 e block-010).

Sem banco, sem rede e sem modelo: `FakeStore`. Sem índice o comportamento é o de sempre (tests/test_api_projects.py).
"""
from __future__ import annotations

import pytest
from test_api_index_delete import CHUNKS, DOCS, TOKEN, GuardWorld

from artigo2md.api.errors import ApiError


@pytest.fixture
def world():
    return GuardWorld(5, sizes=(2, 3, 1, 4, 2))


def project_path(world) -> str:
    return f"/v1/projects/{world.project.id}"


def project_exists(world) -> bool:
    return world.project.id in world.store._state.projects


def test_project_without_index_is_still_deleted_with_204_and_no_audit():
    world = GuardWorld(0)
    reply = world.delete(path=project_path(world))
    assert reply.status_code == 204
    assert not project_exists(world)
    assert world.run(world.store.list_project_deletion_audit(world.project.id)) == []


def test_project_with_documents_but_nothing_indexed_is_deleted_without_confirmation():
    world = GuardWorld(0)

    async def add():
        from index_support import eligible_document

        await eligible_document(world.store, world.project.id, world.source.id, "/pdfs/a.pdf")

    world.run(add())
    assert world.delete(path=project_path(world)).status_code == 204


def test_project_with_index_without_confirmation_is_a_409_with_the_index_size_and_nothing_is_deleted(world):
    reply = world.delete(path=project_path(world))
    assert reply.status_code == 409
    body = reply.json()
    assert body["error"]["code"] == "index_removal_confirmation_required"
    assert body["error"]["message"] == (
        "A operação removeria 5 documentos e 12 trechos do índice. Confirme com a contagem informada."
    )
    assert (body["confirmation"]["operation"], body["confirmation"]["documents"], body["confirmation"]["chunks"]) == (
        "delete_project", 5, 12,
    )
    assert project_exists(world) and world.scope().documents == 5
    assert len(world.store._state.chunks) == 12 and len(world.store._state.documents) == 5
    assert len(world.events("index_removal_refused")) == 1
    assert world.run(world.store.list_project_deletion_audit(world.project.id)) == []  # recusada: nenhuma auditoria


def test_valid_confirmation_deletes_the_project_and_writes_the_audit_that_survives_it(world):
    refusal = world.delete(path=project_path(world)).json()
    data = refusal["confirmation"]
    reply = world.delete(data["token"], data["documents"], data["chunks"], path=project_path(world))
    assert reply.status_code == 204
    assert not project_exists(world)
    assert world.store._state.chunks == {} and world.store._state.index_runs == {}  # cascata do índice
    assert world.store._state.index_removals == {} and world.store._state.removal_confirmations == {}
    audit = world.run(world.store.list_project_deletion_audit(world.project.id))
    assert [(a.documents_count, a.chunks_count, a.origin) for a in audit] == [(5, 12, "api")]
    assert set(vars(audit[0])) == {"id", "project_id", "documents_count", "chunks_count", "origin", "removed_at"}
    assert data["token"] not in repr(audit)
    # o identificador do projeto não existe mais; a auditoria é só números (sem nome, caminho nem texto)
    assert world.delete(path=project_path(world)).status_code == 404


def test_a_delete_index_token_does_not_authorize_deleting_the_project_and_the_reverse(world):
    index_token = world.delete().json()["confirmation"]
    reply = world.delete(index_token["token"], 5, 12, path=project_path(world))
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "index_removal_confirmation_invalid"
    assert reply.json()["confirmation"]["operation"] == "delete_project"
    assert project_exists(world)
    project_token = reply.json()["confirmation"]
    reverse = world.delete(project_token["token"], 5, 12)  # DELETE /index com token de `delete_project`
    assert reverse.status_code == 409 and reverse.json()["error"]["code"] == "index_removal_confirmation_invalid"
    assert world.scope().documents == 5


def test_stale_count_expired_and_reused_confirmations_are_refused_for_the_project_too(world):
    first = world.delete(path=project_path(world)).json()["confirmation"]
    bad = world.delete(first["token"], 4, 12, path=project_path(world))  # contagem diferente
    assert bad.status_code == 409 and project_exists(world)
    second = bad.json()["confirmation"]
    world.store._state.clock += 11 * 60 * 1_000_000  # vence
    expired = world.delete(second["token"], 5, 12, path=project_path(world))
    assert expired.status_code == 409 and project_exists(world)
    third = expired.json()["confirmation"]
    assert world.delete(third["token"], 5, 12, path=project_path(world)).status_code == 204
    # reuso: o projeto já foi (404), e nada mais é consumido
    assert world.delete(third["token"], 5, 12, path=project_path(world)).status_code == 404


def test_a_failure_before_commit_keeps_the_project_and_gives_the_token_back(world, monkeypatch):
    data = world.delete(path=project_path(world)).json()["confirmation"]

    def refuse(_plan):
        raise ApiError("data_dir_permission_denied")

    monkeypatch.setattr("artigo2md.api.routes.projects.check_removable", refuse)
    failed = world.delete(data["token"], data["documents"], data["chunks"], path=project_path(world))
    assert failed.status_code == 503 and project_exists(world) and world.scope().documents == 5
    assert world.run(world.store.list_project_deletion_audit(world.project.id)) == []  # nenhuma linha sem exclusão
    monkeypatch.undo()
    assert world.delete(data["token"], data["documents"], data["chunks"], path=project_path(world)).status_code == 204
    assert len(world.run(world.store.list_project_deletion_audit(world.project.id))) == 1


def test_archived_project_may_be_deleted_under_the_guard_but_other_index_writes_are_409(world):
    world.run(world.store.archive_project(world.project.id))
    pid = world.project.id
    with world.client() as client:
        for method, path in (("POST", f"/v1/projects/{pid}/index/rebuild"), ("POST", f"/v1/projects/{pid}/index/retry"),
                             ("PATCH", f"/v1/projects/{pid}/index/settings")):
            reply = client.request(method, path, json={"auto_index": True} if method == "PATCH" else None)
            assert reply.status_code == 409 and reply.json()["error"]["code"] == "project_archived", path
    refusal = world.delete(path=project_path(world))
    assert refusal.status_code == 409 and refusal.json()["error"]["code"] == "index_removal_confirmation_required"
    data = refusal.json()["confirmation"]
    assert world.delete(data["token"], 5, 12, path=project_path(world)).status_code == 204
    assert [a.documents_count for a in world.run(world.store.list_project_deletion_audit(pid))] == [5]
