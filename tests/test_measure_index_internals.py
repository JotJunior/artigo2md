"""Medições de baixo nível do índice (tarefas 12.2.3, 12.2.4 e 12.5 de `document-index`): funções puras e relatórios com
amostras sintéticas, sem Docker, sem modelo e sem rede. O script vive em `tools/` (fora do pacote instalado)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "measure_index_internals.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("measure_index_internals_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _explain(index=None, exec_ms=1.5):
    leaf = {"Node Type": "Index Scan", "Index Name": index} if index else {"Node Type": "Seq Scan"}
    return [{"Plan": {"Node Type": "Limit", "Plans": [{"Node Type": "Sort", "Plans": [leaf]}]},
             "Execution Time": exec_ms, "Planning Time": 0.2}]


def test_plan_helpers(tool):
    plan = _explain("chunks_embedding_hnsw_idx")
    assert [n["Node Type"] for n in tool.plan_nodes(plan[0]["Plan"])] == ["Limit", "Sort", "Index Scan"]
    assert tool.uses_index(plan, "chunks_embedding_hnsw_idx")
    assert not tool.uses_index(_explain(), "chunks_embedding_hnsw_idx")
    assert tool.node_types(plan)[-1] == "Index Scan (chunks_embedding_hnsw_idx)"
    assert (tool.execution_ms(plan), tool.planning_ms(plan)) == (1.5, 0.2)


def test_vector_literal_and_overlap(tool):
    assert tool.vector_literal([1, 0.5]) == "[1.0,0.5]"
    assert tool.overlap([1, 2, 3, 4], [4, 3, 9, 8]) == 0.5
    assert tool.overlap([], [1]) == 1.0


def test_operator_database_port_is_refused(tool):
    with pytest.raises(SystemExit):
        tool.check_db_port(5432)
    tool.check_db_port(55441)


def test_sql_copies_still_match_the_repository_queries(tool):
    source = (ROOT / "src" / "artigo2md" / "store" / "repository.py").read_text(encoding="utf-8")
    for fragment in ("JOIN index_documents x ON x.active_run_id = c.run_id AND x.document_id = c.document_id",
                     "WHERE c.project_id = $2 AND c.embedding_model_id = $3 AND c.embedding IS NOT NULL",
                     "ORDER BY c.embedding <=> $1::vector LIMIT $4",
                     "CROSS JOIN websearch_to_tsquery('simple', $2) AS q(query)",
                     "WHERE c.project_id = $1 AND c.embedding_model_id = $3 AND c.search_vector @@ q.query",
                     "ORDER BY text_rank DESC, c.id LIMIT $4"):
        assert fragment in source
    for fragment in ("c.embedding <=> $1::vector", "c.embedding_model_id = $3", "websearch_to_tsquery('simple', $2)"):
        assert fragment in tool.VECTOR_SQL + tool.TEXT_SQL


def test_rpc_report_from_the_raw(tool):
    rows = [{"scenario": s, "kind": k, "seconds": 0.01 * (i + 1), "reply_type": "x", "backlog_at_send": b}
            for s, b in (("idle", 0), ("behind_batches", 9)) for k in ("embed_query", "rerank") for i in range(5)]
    raw = {"samples": 5, "backlog_batches": 10, "chunks_per_batch": 32, "chunk_chars": 2000, "rerank_passages": 50,
           "rows": rows}
    text = tool.render_rpc_report(raw)
    assert "| behind_batches | rerank | 5 | 0 | 10.0 | 30.0 | 50.0 | 50.0 | 9–9 |" in text


def test_sql_report_from_the_raw(tool):
    def row(i):
        return {"id": f"q{i}", "kind": "acronym",
                "vector": {"execution_ms": 1.0 + i, "planning_ms": 0.1, "hnsw": False, "gin": False, "nodes": ["Seq Scan"]},
                "text": {"execution_ms": 0.1, "planning_ms": 0.1, "hnsw": False, "gin": True,
                         "nodes": ["Bitmap Index Scan (chunks_search_vector_idx)"]}}

    raw = {"project_id": 2, "server_version": "18.7", "pgvector_version": "0.8.7", "hnsw_index_definition": "CREATE INDEX x",
           "chunks_per_project": [{"project_id": 2, "chunks": 722, "documents": 61}], "total_chunks": 722,
           "rows": [row(0), row(1)], "vector_by_project": [{"project_id": 2, "chunks": 722, "execution_ms": 1.3,
                                                              "hnsw": False, "nodes": ["Seq Scan"]}],
           "forced_hnsw": [{"project_id": 2, "query_id": "q0", "exact_count": 50, "hnsw_count": 50, "overlap": 0.9,
                            "exact_ms": 1.0, "hnsw_ms": 0.8, "exact_uses_hnsw": False, "forced_uses_hnsw": True}]}
    text = tool.render_sql_report(raw)
    assert "projeto 2: 722 trechos em 61 documentos" in text and "GIN em 2 de 2" in text
    assert "| 2 | 1 | 0 | 1 | 50 | 50 | 0.900 | 0.900 | 1.00 | 1.00 | 0.80 | 0.80 |" in text
