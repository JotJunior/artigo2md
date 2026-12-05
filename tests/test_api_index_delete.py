"""`DELETE /v1/projects/{id}/index` e a regra da trava (document-index, tarefas 10.1 a 10.2; FR-027 a FR-032, SC-006;
US5 cenários 1 a 3, 5, 7, 8 e 11; block-008, block-010, block-012).

Sem banco, sem rede e sem modelo: `FakeStore` (paridade conferida em tests/test_fake_store_parity.py). Os valores de
token são os que a API devolve na recusa; nada é segredo real.
"""
from __future__ import annotations

import asyncio
import shutil
import tempfile
import weakref
from pathlib import Path

import pytest
from fake_store import FakeStore
from fastapi.testclient import TestClient
from index_guard_scenarios import seed

from artigo2md.api import removal_guard
from artigo2md.api.app import create_app
from artigo2md.api.settings import DATA_DIR_HOST_VAR, DATA_DIR_MOUNT_VAR, ApiSettings

TOKEN, DOCS, CHUNKS = "X-Index-Removal-Token", "X-Index-Removal-Documents", "X-Index-Removal-Chunks"


class GuardWorld:
    """`FakeStore` com um projeto de `count` documentos indexados (um trecho cada, salvo `sizes`)."""

    def __init__(self, count: int = 20, sizes: tuple[int, ...] | None = None, name: str = "Acervo") -> None:
        self.store = FakeStore(index_scope="real")
        self.sizes = sizes if sizes is not None else (1,) * count
        self.project, self.source, self.model, self.docs = asyncio.run(seed(self.store, name, self.sizes))
        mount = tempfile.mkdtemp(prefix="artigo2md-guard-")  # pasta de dados temporária (DELETE /projects a exige)
        weakref.finalize(self, shutil.rmtree, mount, True)
        self.settings = ApiSettings.from_env(
            {DATA_DIR_HOST_VAR: "/Users/teste/dados", DATA_DIR_MOUNT_VAR: mount}, Path("/nonexistent-cwd-for-tests")
        )

    def client(self) -> TestClient:
        return TestClient(create_app(self.settings, store=self.store), base_url="http://127.0.0.1")

    def run(self, coro):
        return asyncio.run(coro)

    def scope(self, project_id: int | None = None):
        return self.run(self.store.lock_index_removal_scope(project_id or self.project.id))

    def events(self, event_type: str, project_id: int | None = None) -> list:
        events = self.run(self.store.list_events(project_id or self.project.id, limit=500))
        return [e for e in events if e.event_type == event_type]

    def delete(self, token: str | None = None, documents=None, chunks=None, path: str | None = None):
        headers = {}
        if token is not None:
            headers[TOKEN] = token
        if documents is not None:
            headers[DOCS] = str(documents)
        if chunks is not None:
            headers[CHUNKS] = str(chunks)
        with self.client() as client:
            return client.delete(path or f"/v1/projects/{self.project.id}/index", headers=headers)

    def confirm(self, refusal: dict, **overrides):
        data = refusal["confirmation"]
        return self.delete(
            overrides.get("token", data["token"]), overrides.get("documents", data["documents"]),
            overrides.get("chunks", data["chunks"]),
        )


@pytest.fixture
def world():
    return GuardWorld(20)


# ── US5 cenário 1: 20 indexados sem confirmação ─────────────────────────────────────────────────────────────────
def test_20_indexed_without_confirmation_refuses_with_counts_and_deletes_nothing(world):
    before = (world.scope(), len(world.store._state.chunks), len(world.store._state.index_runs))
    reply = world.delete()
    assert reply.status_code == 409
    body = reply.json()
    assert body["error"]["code"] == "index_removal_confirmation_required"
    assert body["error"]["message"] == (
        "A operação removeria 20 documentos e 20 trechos do índice. Confirme com a contagem informada."
    )
    confirmation = body["confirmation"]
    assert set(confirmation) == {"token", "operation", "documents", "chunks", "expires_at"}
    assert (confirmation["operation"], confirmation["documents"], confirmation["chunks"]) == ("delete_index", 20, 20)
    assert len(confirmation["token"]) == 43  # 32 bytes de `secrets` em base64 seguro para cabeçalho (>= 128 bits)
    after = (world.scope(), len(world.store._state.chunks), len(world.store._state.index_runs))
    assert after == before  # contagens iguais antes e depois: nada apagado
    refused = world.events("index_removal_refused")  # FR-030: a recusa fica no histórico
    assert len(refused) == 1 and "20 documentos e 20 trechos" in refused[0].message
    assert world.events("index_removed") == []


def test_the_token_is_not_stored_only_its_sha256_and_is_never_in_history(world):
    confirmation = world.delete().json()["confirmation"]
    token = confirmation["token"]
    stored = list(world.store._state.removal_confirmations.values())
    assert len(stored) == 1
    assert stored[0].token_sha256 == removal_guard.guard.hash_token(token) and token.encode() not in stored[0].token_sha256
    assert all(token not in e.message for e in world.store._state.events)
    assert all(token not in repr(item) for item in stored)


def test_it_is_a_valid_json_object_with_a_future_expiry_of_ten_minutes(world):
    from datetime import datetime, timedelta

    confirmation = world.delete().json()["confirmation"]
    expires = datetime.fromisoformat(confirmation["expires_at"])
    stored = next(iter(world.store._state.removal_confirmations.values()))
    assert stored.expires_at == expires and expires - stored.created_at == timedelta(minutes=10)


# ── cenário 2: confirmação válida ───────────────────────────────────────────────────────────────────────────────
def test_valid_confirmation_removes_and_registers_count_instant_and_origin(world):
    refusal = world.delete().json()
    reply = world.confirm(refusal)
    assert reply.status_code == 204 and reply.content == b""
    scope = world.scope()
    assert (scope.documents, scope.chunks) == (0, 0)
    removed = world.events("index_removed")
    assert len(removed) == 1 and "20 documentos e 20 trechos" in removed[0].message
    [row] = world.store._state.index_removals.values()
    assert (row.operation, row.documents_count, row.chunks_count, row.origin) == ("delete_index", 20, 20, "api")
    assert row.removed_at is not None
    assert len(world.run(world.store.list_documents(world.project.id))) == 20  # os documentos ficam


def test_no_headers_other_than_the_three_are_needed_and_extra_ones_are_ignored(world):
    refusal = world.delete().json()
    data = refusal["confirmation"]
    with world.client() as client:
        reply = client.delete(
            f"/v1/projects/{world.project.id}/index",
            headers={TOKEN: data["token"], DOCS: str(data["documents"]), CHUNKS: str(data["chunks"]), "X-Outro": "1"},
        )
    assert reply.status_code == 204


# ── cenário 3 e FR-029: contagem que mudou, reuso, vencido, outra operação ou projeto ───────────────────────────
def test_count_that_changed_between_refusal_and_confirmation_is_refused_with_a_new_one(world):
    first = world.delete().json()
    # um documento a mais é indexado entre a recusa e a confirmação
    async def add_one():
        from index_support import eligible_document, index_document

        document, job = await eligible_document(world.store, world.project.id, world.source.id, "/pdfs/novo.pdf")
        request = await world.store.create_index_request(world.project.id, "document", 1)
        await index_document(world.store, request.id, document.id, job.id, world.model.id, 1, nonce="nonce-novo-0001")

    world.run(add_one())
    reply = world.confirm(first)
    assert reply.status_code == 409
    body = reply.json()
    assert body["error"]["code"] == "index_removal_confirmation_invalid"
    assert (body["confirmation"]["documents"], body["confirmation"]["chunks"]) == (21, 21)  # contagem atual
    assert body["confirmation"]["token"] != first["confirmation"]["token"]
    assert world.scope().documents == 21  # nada apagado
    assert len(world.events("index_removal_refused")) == 2
    # a confirmação antiga nunca mais vale, nem com a contagem nova
    again = world.confirm(first, documents=21, chunks=21)
    assert again.status_code == 409 and again.json()["error"]["code"] == "index_removal_confirmation_invalid"
    assert world.scope().documents == 21
    # cada tentativa que falha emite outra e invalida a anterior: `body` foi superada pela recusa de `again`
    assert world.confirm(body).status_code == 409
    last = world.delete().json()
    assert world.confirm(last).status_code == 204 and world.scope().documents == 0


def test_a_confirmation_is_single_use_even_when_the_same_request_is_repeated(world):
    refusal = world.delete().json()
    assert world.confirm(refusal).status_code == 204
    # índice refeito; o token usado não vale para a nova remoção
    world.run(_reindex(world, 20))
    reply = world.confirm(refusal)
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "index_removal_confirmation_invalid"
    assert world.scope().documents == 20


async def _reindex(world: GuardWorld, count: int) -> None:
    from index_support import eligible_document, index_document

    request = await world.store.create_index_request(world.project.id, "full_load", count)
    for number in range(count):
        document, job = await eligible_document(
            world.store, world.project.id, world.source.id, f"/pdfs/refeito{number}.pdf"
        )
        await index_document(
            world.store, request.id, document.id, job.id, world.model.id, 1, nonce=f"nonce-refeito-{number:04d}"
        )


def test_a_wrong_count_header_is_refused_and_invalidates_that_token(world):
    first = world.delete().json()
    reply = world.confirm(first, documents=19)
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "index_removal_confirmation_invalid"
    assert world.scope().documents == 20
    # com o token antigo e a contagem certa: já foi substituído por outro
    assert world.confirm(first).status_code == 409
    assert world.scope().documents == 20


@pytest.mark.parametrize("headers", [
    {TOKEN: "token-inventado"},  # sem contagens
    {TOKEN: "token-inventado", DOCS: "20", CHUNKS: "20"},  # token desconhecido
    {TOKEN: "token-inventado", DOCS: "vinte", CHUNKS: "20"},
    {TOKEN: "token-inventado", DOCS: "-20", CHUNKS: "20"},
    {TOKEN: "token-inventado", DOCS: "20", CHUNKS: ""},
    {TOKEN: "token-inventado", DOCS: "2" * 40, CHUNKS: "20"},
    {TOKEN: "t" * 5000, DOCS: "20", CHUNKS: "20"},
    {TOKEN: "", DOCS: "20", CHUNKS: "20"},
    {TOKEN: b"n\xe3o-\xe7", DOCS: "20", CHUNKS: "20"},  # bytes fora de ASCII
])
def test_malformed_or_unknown_confirmation_is_a_409_invalid_with_a_new_token_never_a_500(world, headers):
    with world.client() as client:
        reply = client.delete(f"/v1/projects/{world.project.id}/index", headers=headers)
    assert reply.status_code == 409, reply.text
    assert reply.json()["error"]["code"] == "index_removal_confirmation_invalid"
    assert reply.json()["confirmation"]["documents"] == 20
    assert world.scope().documents == 20
    sent = str(headers[TOKEN])[:20]
    assert not sent or sent not in reply.text  # a mensagem nunca ecoa o que o cliente mandou


def test_expired_confirmation_is_refused_with_a_new_one(world):
    first = world.delete().json()
    world.store._state.clock += 11 * 60 * 1_000_000  # 11 minutos do relógio interno do fake
    reply = world.confirm(first)
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "index_removal_confirmation_invalid"
    assert world.scope().documents == 20


def test_a_token_from_another_operation_or_project_is_refused(world):
    other = GuardWorld(3, name="Outro")
    # token de `delete_index` do próprio projeto não vale para `delete_project` (e a recusa do projeto é separada)
    index_refusal = world.delete().json()
    reply = world.delete(
        index_refusal["confirmation"]["token"], 20, 20, path=f"/v1/projects/{world.project.id}"
    )
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "index_removal_confirmation_invalid"
    assert reply.json()["confirmation"]["operation"] == "delete_project"
    assert world.scope().documents == 20
    # o token de `delete_index` do projeto continua vivo: um por (projeto, operação)
    assert world.confirm(index_refusal).status_code == 204
    # token de outro projeto no mesmo store
    foreign = other.delete().json()["confirmation"]
    store_two = world.store
    # reaproveita o MESMO store para dois projetos
    second_project, *_ = world.run(seed(store_two, "Segundo", (1, 1, 1)))
    with world.client() as client:
        refused = client.delete(f"/v1/projects/{second_project.id}/index")
        assert refused.status_code == 409
        own = refused.json()["confirmation"]
        bad = client.delete(
            f"/v1/projects/{second_project.id}/index",
            headers={TOKEN: foreign["token"], DOCS: "3", CHUNKS: "3"},
        )
        assert bad.status_code == 409 and bad.json()["error"]["code"] == "index_removal_confirmation_invalid"
        assert bad.json()["confirmation"]["token"] != own["token"]
    assert world.scope(second_project.id).documents == 3


# ── cenários 5, 7 e 8: a regra, no nível do serviço (nenhuma rota remove só alguns documentos nesta feature) ──────
async def _authorize(store, project_id, operation, removing, *, indexed, chunks=0, presented=None):
    async with store.transaction() as tx:
        await tx.lock_index_removal_scope(project_id)
        refusal = await removal_guard.authorize_removal(
            tx, project_id, operation, indexed_documents=indexed, removing_documents=removing,
            removing_chunks=chunks, presented=presented or removal_guard.PresentedConfirmation(),
        )
    return refusal


def test_small_removal_of_one_of_20_passes_and_reprocess_never_triggers_the_guard(world):
    store, pid = world.store, world.project.id
    assert world.run(_authorize(store, pid, "delete_documents", 1, indexed=20)) is None  # 5%
    assert world.run(_authorize(store, pid, "delete_documents", 4, indexed=20)) is None  # 20% exatos não aciona
    refusal = world.run(_authorize(store, pid, "delete_documents", 5, indexed=20, chunks=5))  # 25% > 20%
    assert refusal is not None and refusal.code == "index_removal_confirmation_required"
    assert refusal.extra["confirmation"]["operation"] == "delete_documents"
    # substituição dos trechos de UM documento por reprocessamento nunca aciona (cenário 7), nem com tudo
    assert world.run(_authorize(store, pid, "document_reprocess", 20, indexed=20)) is None


def test_project_with_4_indexed_lets_one_document_pass_but_the_whole_index_needs_confirmation():
    world = GuardWorld(4)
    store, pid = world.store, world.project.id
    assert world.run(_authorize(store, pid, "delete_documents", 1, indexed=4)) is None  # abaixo do piso de 5
    assert world.run(_authorize(store, pid, "delete_documents", 3, indexed=4)) is None  # 75%, mas abaixo do piso
    assert world.run(_authorize(store, pid, "delete_documents", 4, indexed=4)).code == (
        "index_removal_confirmation_required"
    )  # o índice inteiro
    assert world.delete().status_code == 409  # DELETE /index = índice inteiro: exige
    assert world.scope().documents == 4


def test_removals_in_the_window_add_up_and_the_base_is_indexed_now_plus_removed_in_the_window():
    # 17 indexados agora + 3 removidos na janela = base 20 (block-012, opção B)
    world = GuardWorld(17)
    store, pid = world.store, world.project.id
    world.run(store.record_index_removal(pid, "delete_documents", 3, 3, "api"))
    # 1 agora: acumulado 3 + 1 = 4 de base 20 = 20% exatos: passa (na base "indexados agora" seriam 4 de 17 = 23,5%)
    assert world.run(_authorize(store, pid, "delete_documents", 1, indexed=17)) is None
    # 2 agora: acumulado 5 de base 20 = 25%: exige
    assert world.run(_authorize(store, pid, "delete_documents", 2, indexed=17)).code == (
        "index_removal_confirmation_required"
    )
    # `document_reprocess` na janela não conta
    world.run(store.record_index_removal(pid, "document_reprocess", 10, 10, "auto"))
    assert world.run(_authorize(store, pid, "delete_documents", 1, indexed=17)) is None


def test_many_small_requests_in_sequence_are_worth_the_same_as_one_request_of_that_size():
    world = GuardWorld(20)
    store, pid = world.store, world.project.id
    for _ in range(4):  # quatro pedidos de 1 documento: cada um abaixo do limite
        indexed = world.scope().documents
        assert world.run(_authorize(store, pid, "delete_documents", 1, indexed=indexed)) is None
        world.run(store.record_index_removal(pid, "delete_documents", 1, 1, "api"))
    # o quinto pedido (acumulado 5 de base 20 = 25%) é o que ultrapassa e exige confirmação
    assert world.run(_authorize(store, pid, "delete_documents", 1, indexed=16)).code == (
        "index_removal_confirmation_required"
    )
    # um pedido único de 5 de 20 daria o mesmo resultado
    fresh = GuardWorld(20)
    assert fresh.run(_authorize(fresh.store, fresh.project.id, "delete_documents", 5, indexed=20)).code == (
        "index_removal_confirmation_required"
    )


# ── projeto arquivado (block-010), índice vazio, 404 ────────────────────────────────────────────────────────────
def test_archived_project_may_clear_the_index_but_always_under_the_guard(world):
    world.run(world.store.archive_project(world.project.id))
    refusal = world.delete()
    assert refusal.status_code == 409 and refusal.json()["error"]["code"] == "index_removal_confirmation_required"
    assert world.scope().documents == 20
    assert world.confirm(refusal.json()).status_code == 204
    assert world.scope().documents == 0


def test_empty_index_deletes_without_confirmation_and_unknown_project_is_404():
    world = GuardWorld(0)
    assert world.delete().status_code == 204
    assert world.events("index_removal_refused") == [] and world.events("index_removed") == []
    assert world.delete(path="/v1/projects/9999/index").status_code == 404


def test_delete_index_on_a_test_scope_database_is_503_index_test_scope():
    world = GuardWorld(3)
    world.store._state.index_scope = "test"
    reply = world.delete()
    assert reply.status_code == 503 and reply.json()["error"]["code"] == "index_test_scope"
    assert world.scope().documents == 3
