"""`POST /v1/projects/{id}/search` (document-index, tarefa 9.2; US2 cenários 1 a 5 e 9; FR-001, FR-011 a FR-016).

Sem banco nem worker: `FakeStore` reproduz o repositório (paridade em tests/test_fake_store_parity.py) e `StubRpc`
devolve vetores e pontuações escolhidos pelo teste (o cliente RPC real tem os seus testes em tests/test_api_rpc.py).
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fake_store import FakeStore
from fastapi.testclient import TestClient
from index_support import PAGE_MAP_PRESENT, QUALITY, basis, eligible_document, project_with_source

from artigo2md.api.app import create_app
from artigo2md.api.rpc import RpcUnavailable
from artigo2md.api.settings import ApiSettings
from artigo2md.indexing.normalize import normalize_text
from artigo2md.store.models import ChunkInput

RESULT_KEYS = {"chunk_id", "document_id", "document_name", "page_kind", "page_start", "page_end", "char_start",
               "char_end", "text", "match", "scores", "reranked", "outdated", "document_absent"}


def _settings() -> ApiSettings:
    return ApiSettings.from_env({}, Path("/nonexistent-cwd-for-tests"))


class StubRpc:
    """Dublê do `RpcClient`: vetor por consulta e pontuação de reordenação por texto da passagem."""

    def __init__(self, vectors=None, rerank_scores=None):
        self.vectors = vectors or {}
        self.rerank_scores = rerank_scores or {}  # texto da passagem -> pontuação
        self.embed_error: str | None = None
        self.rerank_error: str | None = None
        self.embedded: list[str] = []
        self.reranked: list[list[tuple[int, str]]] = []

    async def embed_query(self, model, query):
        self.embedded.append(query)
        if self.embed_error:
            raise RpcUnavailable(self.embed_error)
        return tuple(self.vectors.get(query, basis(700)))

    async def rerank(self, model, query, passages):
        self.reranked.append(list(passages))
        if self.rerank_error:
            raise RpcUnavailable(self.rerank_error)
        return {ident: float(self.rerank_scores.get(text, 0.0)) for ident, text in passages}


async def _model(store):
    config = _settings().index
    return await store.register_embedding_model(config.embedding_model, config.embedding_revision)


async def index_texts(store, request_id, document, job, model_id, items, *, page_kind="page"):
    """Run completa com texto e vetor escolhidos: `items` = [(texto, vetor)]."""
    run = await store.open_index_run(request_id, document.id, job.id, model_id, "nonce-de-teste-0001",
                                     chunk_count=len(items), batch_count=1)
    chunks = []
    for i, (text, _) in enumerate(items):
        unknown = page_kind == "unknown"
        chunks.append(ChunkInput(i, page_kind, None if unknown else i + 1, None if unknown else i + 1,
                                 i * 100, i * 100 + 99, text, normalize_text(text)))
    await store.add_index_chunks(run.id, chunks)
    await store.start_index_run(run.id)
    await store.write_index_vectors(run.id, [(i, vector) for i, (_, vector) in enumerate(items)])
    return await store.complete_index_run(run.id)


class World:
    """Dois projetos; o primeiro tem três documentos indexados e um sem mapa."""

    def __init__(self):
        self.store = FakeStore(index_scope="real")
        self.rpc = StubRpc()
        asyncio.run(self._seed())

    async def _seed(self):
        store = self.store
        self.project, source = await project_with_source(store, "Acervo")
        self.other, other_source = await project_with_source(store, "Outro acervo")
        self.model = await _model(store)
        request = await store.create_index_request(self.project.id, "full_load", 3)
        self.contract_doc, self.contract_job = await eligible_document(store, self.project.id, source.id,
                                                                       "/pdfs/contrato.pdf")
        await index_texts(store, request.id, self.contract_doc, self.contract_job, self.model.id, [
            ("O contrato CPF-2024 define o prazo de entrega.", basis(0)),
            ("Anexo com a tabela de preços e multas.", basis(1)),
        ])
        self.report_doc, self.report_job = await eligible_document(store, self.project.id, source.id,
                                                                   "/pdfs/relatorio.pdf")
        await index_texts(store, request.id, self.report_doc, self.report_job, self.model.id, [
            ("Resultado da avaliação de desempenho dos sistemas.", basis(2)),
            ("Redes neurais convolucionais reconhecem imagens.", basis(3)),
            ("As neurais redes não formam uma frase em ordem.", basis(4)),
        ])
        self.third_doc, self.third_job = await eligible_document(store, self.project.id, source.id,
                                                                 "/pdfs/pasta/guia.pdf")
        await index_texts(store, request.id, self.third_doc, self.third_job, self.model.id, [
            ("Guia rápido de instalação.", basis(5)),
        ])
        self.pending_doc, _ = await eligible_document(store, self.project.id, source.id, "/pdfs/pendente.pdf")
        self.no_map_doc, _ = await eligible_document(store, self.project.id, source.id, "/pdfs/sem-mapa.pdf",
                                                     page_map="none")
        # outro projeto, com texto que também casa
        other_request = await store.create_index_request(self.other.id, "full_load", 1)
        self.foreign_doc, self.foreign_job = await eligible_document(store, self.other.id, other_source.id,
                                                                     "/pdfs/alheio.pdf")
        await index_texts(store, other_request.id, self.foreign_doc, self.foreign_job, self.model.id, [
            ("O contrato CPF-2024 do outro projeto.", basis(0)),
        ])

    def client(self) -> TestClient:
        return TestClient(create_app(_settings(), store=self.store, rpc_client=self.rpc),
                          base_url="http://127.0.0.1")

    def search(self, body, project_id=None):
        with self.client() as client:
            return client.post(f"/v1/projects/{project_id or self.project.id}/search", json=body)


@pytest.fixture()
def world():
    return World()


def ok(reply):
    assert reply.status_code == 200, reply.text
    return reply.json()


# ── cenários da US2 ─────────────────────────────────────────────────────────────────────────────────────────────
def test_acronym_is_found_by_exact_word_and_carries_page_and_document_name(world):
    body = ok(world.search({"query": "CPF-2024"}))
    first = body["results"][0]
    assert set(first) == RESULT_KEYS
    assert first["document_name"] == "contrato.pdf" and first["document_id"] == world.contract_doc.id
    assert first["page_kind"] == "page" and first["page_start"] == 1 and first["page_end"] == 1
    assert first["text"].startswith("O contrato CPF-2024")
    assert first["match"] in ("keyword", "both") and first["scores"]["keyword"] is not None
    assert body["keyword"] == "ok" and body["semantic"] == "ok" and body["warnings"] == []


def test_paraphrase_is_found_by_meaning_without_the_words(world):
    world.rpc.vectors["nota do exame"] = basis(2, 1.0, other=3, other_weight=0.1)
    body = ok(world.search({"query": "nota do exame"}))
    first = body["results"][0]
    assert first["text"].startswith("Resultado da avaliação")
    assert first["match"] == "semantic" and first["scores"]["keyword"] is None
    assert first["scores"]["semantic"] == pytest.approx(1.0, abs=0.01)  # 1 − distância de cosseno
    assert world.rpc.embedded == ["nota do exame"]


def test_match_both_when_the_two_parts_find_the_same_excerpt(world):
    world.rpc.vectors["CPF-2024"] = basis(0)
    first = ok(world.search({"query": "CPF-2024"}))["results"][0]
    assert first["match"] == "both"
    assert first["scores"]["fused"] > 1 / 61  # soma das duas contribuições de RRF (posição 1 nas duas)


def test_reranking_touches_only_the_first_n_and_marks_each_result(world):
    world.rpc.vectors["avaliação"] = basis(2, 1.0, other=3, other_weight=0.5)
    world.rpc.rerank_scores = {"Redes neurais convolucionais reconhecem imagens.": 9.0,
                               "Resultado da avaliação de desempenho dos sistemas.": 1.0}
    body = ok(world.search({"query": "avaliação", "rerank_top_n": 2}))
    assert len(world.rpc.reranked) == 1 and len(world.rpc.reranked[0]) == 2  # só os 2 primeiros foram ao worker
    flags = [r["reranked"] for r in body["results"]]
    assert flags[:2] == [True, True] and not any(flags[2:])
    assert body["results"][0]["text"].startswith("Redes neurais")  # a reordenação mudou a ordem dos N
    assert body["rerank"] == "ok" and body["results"][0]["scores"]["rerank"] == 9.0
    assert body["results"][2]["scores"]["rerank"] is None  # fora dos N: sem pontuação (nunca zero inventado)


def test_rerank_top_n_zero_means_not_requested(world):
    body = ok(world.search({"query": "CPF-2024", "rerank_top_n": 0}))
    assert body["rerank"] == "not_requested" and world.rpc.reranked == []
    assert all(r["reranked"] is False for r in body["results"])


def test_limit_cuts_the_result_list(world):
    world.rpc.vectors["x"] = basis(0)
    assert len(ok(world.search({"query": "x", "limit": 3}))["results"]) == 3
    assert len(ok(world.search({"query": "x"}))["results"]) == 6  # todos os 6 trechos do projeto (padrão 10)


def test_results_never_cross_projects(world):
    body = ok(world.search({"query": "CPF-2024"}))
    assert {r["document_id"] for r in body["results"]} <= {world.contract_doc.id, world.report_doc.id,
                                                           world.third_doc.id}
    assert all("outro projeto" not in r["text"] for r in body["results"])
    mine = ok(world.search({"query": "CPF-2024"}, project_id=world.other.id))
    assert [r["document_id"] for r in mine["results"]] == [world.foreign_doc.id]


def test_document_from_another_project_in_the_filter_is_refused(world):
    reply = world.search({"query": "contrato", "document_ids": [world.foreign_doc.id]})
    assert reply.status_code == 422 and reply.json()["error"]["code"] == "validation_failed"
    assert str(world.foreign_doc.id) not in reply.json()["error"]["message"]


def test_document_filter_restricts_both_parts(world):
    world.rpc.vectors["tabela"] = basis(1)
    body = ok(world.search({"query": "tabela", "document_ids": [world.report_doc.id]}))
    assert {r["document_id"] for r in body["results"]} == {world.report_doc.id}


def test_accent_and_case_do_not_matter(world):
    for query in ("AVALIACAO", "avaliação", "AvAlIaÇãO"):
        body = ok(world.search({"query": query, "rerank_top_n": 0}))
        assert any(r["text"].startswith("Resultado da avaliação") and r["match"] in ("keyword", "both")
                   for r in body["results"]), query


def test_quoted_phrase_must_appear_in_order(world):
    body = ok(world.search({"query": '"redes neurais"', "rerank_top_n": 0}))
    keyword_hits = [r["text"] for r in body["results"] if r["scores"]["keyword"] is not None]
    assert keyword_hits == ["Redes neurais convolucionais reconhecem imagens."]


# ── cobertura (FR-016) ──────────────────────────────────────────────────────────────────────────────────────────
def test_coverage_counts_indexed_over_eligible_and_ignores_not_eligible(world):
    body = ok(world.search({"query": "CPF-2024"}))
    assert body["coverage"] == {"indexed": 3, "eligible": 4}  # 3 indexados + 1 pendente; o sem mapa não conta


def test_coverage_is_zero_of_y_before_any_indexing(world):
    async def fresh():
        project, source = await project_with_source(world.store, "Vazio")
        for name in ("a", "b"):
            await eligible_document(world.store, project.id, source.id, f"/pdfs/{name}.pdf")
        return project
    project = asyncio.run(fresh())
    body = ok(world.search({"query": "qualquer coisa"}, project_id=project.id))
    assert body["results"] == [] and body["coverage"] == {"indexed": 0, "eligible": 2}
    assert body["keyword"] == "ok" and body["semantic"] == "ok" and body["rerank"] == "not_requested"


# ── indicadores por documento e página ──────────────────────────────────────────────────────────────────────────
def test_absent_document_stays_in_the_search_with_the_indicator(world):
    asyncio.run(world.store.set_index_document_absent(world.contract_doc.id, True))
    body = ok(world.search({"query": "CPF-2024"}))
    first = body["results"][0]
    assert first["document_id"] == world.contract_doc.id and first["document_absent"] is True
    assert first["outdated"] is False
    other = [r for r in ok(world.search({"query": "avaliação"}))["results"] if r["document_id"] == world.report_doc.id]
    assert other and other[0]["document_absent"] is False


def test_outdated_document_is_marked_but_still_returned(world):
    async def new_conversion():
        job = await world.store.create_job(world.report_doc.id, "auto")
        await world.store.start_job(job.id)
        await world.store.complete_job(job.id, "/saida/novo.md", "docling", QUALITY, "ok", page_map=PAGE_MAP_PRESENT)
    asyncio.run(new_conversion())
    results = ok(world.search({"query": "avaliação"}))["results"]
    flagged = [r for r in results if r["document_id"] == world.report_doc.id]
    assert flagged and all(r["outdated"] is True for r in flagged)
    assert all(r["outdated"] is False for r in results if r["document_id"] != world.report_doc.id)


def test_unknown_page_is_null_and_never_interpolated(world):
    async def unknown():
        project, source = await project_with_source(world.store, "Sem páginas")
        request = await world.store.create_index_request(project.id, "full_load", 1)
        document, job = await eligible_document(world.store, project.id, source.id, "/pdfs/x.pdf")
        await index_texts(world.store, request.id, document, job, world.model.id,
                          [("texto sem página conhecida", basis(9))], page_kind="unknown")
        return project
    project = asyncio.run(unknown())
    first = ok(world.search({"query": "página conhecida"}, project_id=project.id))["results"][0]
    assert first["page_kind"] == "unknown" and first["page_start"] is None and first["page_end"] is None


# ── regras de projeto e guarda ──────────────────────────────────────────────────────────────────────────────────
def test_archived_project_is_refused_with_409(world):
    asyncio.run(world.store.archive_project(world.project.id))
    reply = world.search({"query": "contrato"})
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "project_archived"
    assert world.rpc.embedded == []


def test_unknown_project_is_404(world):
    reply = world.search({"query": "contrato"}, project_id=999_999)
    assert reply.status_code == 404 and reply.json()["error"]["code"] == "not_found"


def test_test_scope_database_is_refused_before_anything_else(world):
    store = FakeStore(index_scope="test")
    with TestClient(create_app(_settings(), store=store, rpc_client=world.rpc), base_url="http://127.0.0.1") as c:
        reply = c.post("/v1/projects/1/search", json={"query": "contrato"})
    assert reply.status_code == 503 and reply.json()["error"]["code"] == "index_test_scope"
    assert world.rpc.embedded == []


# ── validação da requisição ─────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("body", [
    {},
    {"query": ""},
    {"query": "   "},
    {"query": "x" * 1001},
    {"query": 12},
    {"query": "ok", "limit": 0},
    {"query": "ok", "limit": 51},
    {"query": "ok", "limit": "10"},
    {"query": "ok", "limit": True},
    {"query": "ok", "rerank_top_n": -1},
    {"query": "ok", "rerank_top_n": 51},
    {"query": "ok", "document_ids": []},
    {"query": "ok", "document_ids": "1"},
    {"query": "ok", "document_ids": [1] * 2},
    {"query": "ok", "document_ids": list(range(1, 102))},
    {"query": "ok", "document_ids": [0]},
    {"query": "ok", "extra": 1},
    {"query": "com\x00nulo"},
    [],
    "texto",
])
def test_invalid_requests_are_422_validation_failed(world, body):
    reply = world.search(body)
    assert reply.status_code == 422 and reply.json()["error"]["code"] == "validation_failed", reply.text
    assert world.rpc.embedded == []


def test_query_with_exactly_1000_characters_after_trimming_is_accepted(world):
    body = ok(world.search({"query": "  " + "a" * 1000 + "  "}))
    assert body["keyword"] == "ok" and all(r["match"] == "semantic" for r in body["results"])
    assert world.rpc.embedded == ["a" * 1000]  # a consulta chega aparada, inteira
