"""A consulta é sempre dado (document-index, tarefa 9.4; FR-018, US2 cenário 8).

Três frentes, sem banco nem worker reais:
- auditoria estática (9.4.1): nenhum comando de banco da busca é montado por concatenação ou formatação de texto;
- consultas hostis pela rota: chegam inteiras, como parâmetro, ao `store` e ao RPC, e nunca viram erro 500;
- a consulta nunca vira nome de fila nem routing key do RPC.
"""
from __future__ import annotations

import ast
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_amqp import FakeBroker
from test_api_search import StubRpc, World, ok  # noqa: F401

from artigo2md.api.rpc import RpcClient, RpcUnavailable
from artigo2md.embedding import contract, topology as index_topology
from artigo2md.indexing.normalize import normalize_text

REPOSITORY = Path(__file__).resolve().parents[1] / "src" / "artigo2md" / "store" / "repository.py"
SEARCH_FUNCTIONS = {"search_index_text", "search_index_vector", "_set_search_timeout", "list_index_documents"}
DB_METHODS = {"fetch", "fetchrow", "fetchval", "execute"}

HOSTILE = [
    "'; DROP TABLE chunks; --",
    "\" OR 1=1 --",
    "a'b\"c",
    "contrato; DELETE FROM chunks",
    "\\",
    "\\' \\\" \\\\",
    "a & b | !c <-> d :* (e)",
    "-contrato",
    '"frase aberta',
    "$1 $2 ${x} %s {0}",
    "SELECT * FROM chunks WHERE 1=1",
    "'' OR ''=''",
    "%_",
    "😀 ‮ ﷺ",
    "x" * 1000,
]


def test_search_sql_is_never_built_from_text_by_concatenation_or_formatting():  # 9.4.1
    tree = ast.parse(REPOSITORY.read_text(encoding="utf-8"))
    audited = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.AsyncFunctionDef) or node.name not in SEARCH_FUNCTIONS:
            continue
        for call in ast.walk(node):
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and call.func.attr in DB_METHODS and call.args):
                continue
            audited += 1
            sql = call.args[0]
            assert isinstance(sql, ast.Constant) and isinstance(sql.value, str), (
                f"{node.name}: o SQL precisa ser uma constante de texto (linha {call.lineno})"
            )
            assert "{" not in sql.value or "$" in sql.value  # sem marcador de formatação
    assert audited >= 5  # as duas buscas, o timeout e a classificação dos documentos


def test_document_filter_and_query_are_positional_parameters_in_the_search_sql():
    text = REPOSITORY.read_text(encoding="utf-8")
    for needle in ("websearch_to_tsquery('simple', $2)", "c.document_id = ANY($5::bigint[])", "$1::vector"):
        assert needle in text
    assert "set_config('statement_timeout', $1, true)" in text


@pytest.fixture()
def world():
    return World()


@pytest.mark.parametrize("query", HOSTILE)
def test_hostile_query_reaches_the_store_and_the_worker_as_plain_data(world, query):
    seen = {"text": [], "vector": []}
    original_text, original_vector = world.store.search_index_text, world.store.search_index_vector

    async def text(project_id, q, *args, **kwargs):
        seen["text"].append(q)
        return await original_text(project_id, q, *args, **kwargs)

    async def vector(project_id, v, *args, **kwargs):
        seen["vector"].append(len(v))
        return await original_vector(project_id, v, *args, **kwargs)

    world.store.search_index_text, world.store.search_index_vector = text, vector
    reply = world.search({"query": query})
    assert reply.status_code == 200, reply.text
    assert world.rpc.embedded == [query.strip()]  # ao worker: o texto original, aparado
    expected = normalize_text(query.strip())[:1000].strip()
    assert seen["text"] == ([expected] if expected else [])  # ao banco: só a forma normalizada, inteira
    assert seen["vector"] == [768]
    assert reply.json()["keyword"] == "ok"


def test_hostile_query_does_not_change_what_is_in_the_index(world):
    before = ok(world.search({"query": "contrato"}))["coverage"]
    for query in HOSTILE:
        world.search({"query": query})
    assert ok(world.search({"query": "contrato"}))["coverage"] == before
    assert any(r["text"].startswith("O contrato CPF-2024") for r in ok(world.search({"query": "CPF-2024"}))["results"])


@pytest.mark.parametrize("body", [
    {"query": ""},
    {"query": "  \t\n "},
    {"query": "y" * 1001},
    {"query": "a\x00b"},
    {"query": "ok", "document_ids": ["1; DROP TABLE chunks"]},
    {"query": "ok", "document_ids": [{"$ne": 1}]},
    {"query": "ok", "limit": "10; --"},
])
def test_invalid_queries_are_refused_before_anything_runs(world, body):
    reply = world.search(body)
    assert reply.status_code == 422 and reply.json()["error"]["code"] == "validation_failed"
    assert world.rpc.embedded == []
    for fragment in ("DROP", "$ne", "10; --"):
        assert fragment not in reply.text  # nunca ecoa o valor enviado


def test_lone_surrogate_in_the_query_is_refused(world):
    with world.client() as client:
        raw = '{"query": "abc\\ud800def"}'
        reply = client.post(f"/v1/projects/{world.project.id}/search", content=raw,
                            headers={"content-type": "application/json"})
    assert reply.status_code == 422 and world.rpc.embedded == []


@pytest.mark.parametrize("query", ["'; DROP TABLE x; --", "../../etc/passwd", "artigo2md.rpc.rerank", "a b\nc"])
def test_query_never_becomes_a_queue_name_or_routing_key(query):
    broker = FakeBroker()
    client = RpcClient(SimpleNamespace(), timeout=0.2, connect=lambda s: broker.connection(), backoff_start=0.01)
    client.start()
    try:
        deadline = time.monotonic() + 5
        while not client.connected and time.monotonic() < deadline:
            time.sleep(0.005)
        model = contract.ModelRef("fake-embedder", "fake-revision-1", 768)
        with pytest.raises(RpcUnavailable):
            import asyncio
            asyncio.run(client.embed_query(model, query))  # sem worker: expira, mas o pedido foi publicado
    finally:
        client.stop()
    published = [e for e in broker.publish_log if e[0] == ""]
    assert published and all(e[1] == index_topology.QUEUE_RPC_EMBED_QUERY for e in published)
    assert json.loads(published[0][2])["query"] == query  # a consulta só viaja no corpo da mensagem
    assert set(broker.queues) <= {q.name for q in index_topology.REAL.queues} | {
        name for name in broker.queues if name.startswith("amq.rabbitmq.reply-to.")}
