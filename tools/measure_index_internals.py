#!/usr/bin/env python3
"""Medições de baixo nível do índice contra a stack ISOLADA (tarefas 12.2.3, 12.2.4 e 12.5 de `document-index`).

Fora do pacote instalado. Reaproveita por caminho `tools/measure_embed_worker_ram.py` (texto e mensagens sintéticas,
ambiente isolado). Só 127.0.0.1; as portas 5432 e 5672 do operador são recusadas. Subcomandos:

    rpc-wait --token T --out BRUTO.json
        espera de um pedido RPC (`embed_query` e `rerank`) com o worker ocioso e com lotes de 32 trechos na fila,
        medida com um cliente de sondagem apertada (12.2.3)
    sql --state ESTADO.json --token T --out BRUTO.json
        `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` da consulta textual e da vetorial com os vetores reais das consultas
        de referência (obtidos do worker por RPC): tempo de execução e uso do índice HNSW, com dois ou mais projetos
        populados (12.2.4 e 12.5)
    report-rpc / report-sql BRUTO.json --out REL.md
        relatórios gerados SÓ do bruto

Credenciais do banco vêm de `ARTIGO2MD_STACK_ENV` e nunca vão ao bruto nem ao relatório.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import secrets
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = 1
OPERATOR_DB_PORT = 5432
TIGHT_POLL = 0.002


def _load_sibling(name: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ram = _load_sibling("measure_embed_worker_ram")
search = _load_sibling("measure_index_search")


# ══ funções puras (cobertas por tests/test_measure_index_internals.py) ════════════════════════════
def plan_nodes(plan: dict) -> list[dict]:
    """Todos os nós do plano de `EXPLAIN (FORMAT JSON)`, em profundidade."""
    out = [plan]
    for child in plan.get("Plans", []):
        out.extend(plan_nodes(child))
    return out


def uses_index(explain: list[dict], index_name: str) -> bool:
    return any(node.get("Index Name") == index_name for node in plan_nodes(explain[0]["Plan"]))


def node_types(explain: list[dict]) -> list[str]:
    return [f"{n['Node Type']}" + (f" ({n['Index Name']})" if n.get("Index Name") else "")
            for n in plan_nodes(explain[0]["Plan"])]


def execution_ms(explain: list[dict]) -> float:
    return float(explain[0]["Execution Time"])


def planning_ms(explain: list[dict]) -> float:
    return float(explain[0]["Planning Time"])


def summarize_ms(values: list[float]) -> dict:
    return search.summarize(values)


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


def check_db_port(port: int) -> None:
    if port == OPERATOR_DB_PORT:
        raise SystemExit("Recusado: a porta 5432 é a do Postgres do operador. Use o arquivo de ambiente ISOLADO.")


# ══ RPC com sondagem apertada ═════════════════════════════════════════════════════════════════════
class RpcProbe:
    def __init__(self, token: str):
        import pika

        from artigo2md.embedding import contract, topology
        from artigo2md.embedding.model_process import EMBEDDING_DIMENSION
        from artigo2md.embedding.model_registry import EMBEDDING_MODEL, RERANKER_MODEL
        from artigo2md.jobqueue import settings as queue_settings

        credentials = queue_settings.resolve_credentials()
        port = queue_settings.resolve_port()
        ram.check_broker_port(port)
        self.pika, self.contract, self.topology = pika, contract, topology.scoped_test_topology(token)
        self.rk_embed = topology.RK_EMBED
        self.model = contract.ModelRef(EMBEDDING_MODEL.repo_id, EMBEDDING_MODEL.revision, EMBEDDING_DIMENSION)
        self.reranker = contract.ModelRef(RERANKER_MODEL.repo_id, RERANKER_MODEL.revision)
        self.conn = pika.BlockingConnection(pika.ConnectionParameters(
            host="127.0.0.1", port=port, virtual_host="/", heartbeat=60, connection_attempts=1,
            credentials=pika.PlainCredentials(credentials.user, credentials.password)))
        self.channel = self.conn.channel()
        self.channel.confirm_delivery()
        topology.declare(self.channel, self.topology)
        self.replies: dict[str, tuple[float, dict]] = {}
        self.channel.basic_consume("amq.rabbitmq.reply-to", self._on_reply, auto_ack=True)

    def _on_reply(self, _ch, _method, properties, body) -> None:
        self.replies[properties.correlation_id] = (time.perf_counter(), json.loads(body))

    def send(self, kind: str, message: dict) -> tuple[str, float]:
        queue = self.topology.queue_rpc_embed_query if kind == "embed_query" else self.topology.queue_rpc_rerank
        correlation = secrets.token_hex(8)
        body = self.contract.encode(message, max_bytes=self.contract.MAX_RPC_REQUEST_BYTES)
        props = self.pika.BasicProperties(content_type="application/json", correlation_id=correlation,
                                          reply_to="amq.rabbitmq.reply-to", delivery_mode=1)
        sent = time.perf_counter()
        self.channel.basic_publish("", queue, body, props, mandatory=True)
        return correlation, sent

    def wait(self, correlation: str, sent: float, timeout: float = 30.0) -> tuple[float | None, dict | None]:
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            if correlation in self.replies:
                at, body = self.replies.pop(correlation)
                return at - sent, body
            self.conn.process_data_events(time_limit=TIGHT_POLL)
        return None, None

    def call(self, kind: str, message: dict) -> tuple[float | None, dict | None]:
        correlation, sent = self.send(kind, message)
        return self.wait(correlation, sent)

    def embed_message(self, query: str) -> dict:
        return self.contract.build_embed_query(self.model, query)

    def rerank_message(self, query: str, passages: list[dict]) -> dict:
        return self.contract.build_rerank(self.reranker, query, passages)

    def publish_batches(self, count: int, chunk_chars: int) -> None:
        nonce = secrets.token_urlsafe(24)
        for message in ram.make_index_batches(count, chunk_chars, 900001, nonce, self.model):
            body = self.contract.encode(message, max_bytes=self.contract.MAX_INDEX_BATCH_BYTES)
            props = self.pika.BasicProperties(content_type="application/json", delivery_mode=2)
            self.channel.basic_publish(self.topology.exchange_index, self.rk_embed, body, props, mandatory=True)

    def backlog(self) -> int:
        return self.channel.queue_declare(self.topology.queue_embed, passive=True).method.message_count

    def drain(self, timeout: float = 120.0) -> None:
        deadline = time.perf_counter() + timeout
        while self.backlog() and time.perf_counter() < deadline:
            self.conn.process_data_events(time_limit=0.05)

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001
            pass


def command_rpc_wait(args: argparse.Namespace) -> int:
    probe = RpcProbe(args.token)
    passages = ram.make_rerank_passages(2000)
    rows: list[dict] = []
    try:
        for i in range(5):  # aquecimento (modelos já carregados; primeiro uso do cano)
            probe.call("embed_query", probe.embed_message(ram.synthetic_text(i, 100)))
            probe.call("rerank", probe.rerank_message(ram.synthetic_text(i, 100), passages))
        for kind in ("embed_query", "rerank"):
            for i in range(args.samples):
                query = ram.synthetic_text(100 + i, 100)
                message = probe.embed_message(query) if kind == "embed_query" else probe.rerank_message(query, passages)
                seconds, body = probe.call(kind, message)
                rows.append({"scenario": "idle", "kind": kind, "seconds": seconds,
                             "reply_type": (body or {}).get("type"), "backlog_at_send": 0})
        for kind in ("embed_query", "rerank"):
            for i in range(args.samples):
                probe.publish_batches(args.backlog_batches, 2000)
                time.sleep(0.02 * (i % 10))  # espalha o envio ao longo do processamento do primeiro lote
                query = ram.synthetic_text(500 + i, 100)
                message = probe.embed_message(query) if kind == "embed_query" else probe.rerank_message(query, passages)
                backlog = probe.backlog()
                seconds, body = probe.call(kind, message)
                rows.append({"scenario": "behind_batches", "kind": kind, "seconds": seconds,
                             "reply_type": (body or {}).get("type"), "backlog_at_send": backlog})
                probe.drain()
    finally:
        probe.close()
    raw = {"schema": SCHEMA, "started_at": datetime.now(timezone.utc).isoformat(), "samples": args.samples,
           "backlog_batches": args.backlog_batches, "chunks_per_batch": ram.CHUNKS_PER_BATCH, "chunk_chars": 2000,
           "rerank_passages": ram.RERANK_PASSAGES, "rows": rows}
    Path(args.out).write_text(json.dumps(raw, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(rows)} pedidos medidos")
    return 0


# ══ SQL: tempo e plano ════════════════════════════════════════════════════════════════════════════
# Cópia das consultas de `store/repository.py` (`search_index_vector` e `search_index_text`), SEM o `ORDER BY` externo
# (não muda o plano da parte indexada). `tests/test_measure_index_internals.py` confere que os trechos centrais ainda
# aparecem no repositório.
VECTOR_SQL = (
    "SELECT c.id, c.document_id, c.embedding <=> $1::vector AS distance FROM chunks c "
    "JOIN index_documents x ON x.active_run_id = c.run_id AND x.document_id = c.document_id "
    "JOIN index_runs r ON r.id = c.run_id "
    "WHERE c.project_id = $2 AND c.embedding_model_id = $3 AND c.embedding IS NOT NULL "
    "AND ($5::bigint[] IS NULL OR c.document_id = ANY($5::bigint[])) "
    "ORDER BY c.embedding <=> $1::vector LIMIT $4"
)
TEXT_SQL = (
    "SELECT c.id, c.document_id, ts_rank_cd(c.search_vector, q.query) AS text_rank FROM chunks c "
    "JOIN index_documents x ON x.active_run_id = c.run_id AND x.document_id = c.document_id "
    "JOIN index_runs r ON r.id = c.run_id "
    "CROSS JOIN websearch_to_tsquery('simple', $2) AS q(query) "
    "WHERE c.project_id = $1 AND c.embedding_model_id = $3 AND c.search_vector @@ q.query "
    "AND ($5::bigint[] IS NULL OR c.document_id = ANY($5::bigint[])) "
    "ORDER BY text_rank DESC, c.id LIMIT $4"
)
HNSW_INDEX = "chunks_embedding_hnsw_idx"
GIN_INDEX = "chunks_search_vector_idx"


async def _explain(conn, sql: str, args: list, iterative: bool) -> list[dict]:
    async with conn.transaction():
        if iterative:
            await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        text = await conn.fetchval("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, *args)
    return json.loads(text) if isinstance(text, str) else text


FORCE_HNSW = ("SET LOCAL enable_seqscan = off", "SET LOCAL enable_bitmapscan = off", "SET LOCAL enable_sort = off")


async def _ids(conn, sql: str, args: list, forced: bool) -> tuple[list[int], list[dict], float]:
    """Ids devolvidos (ordem do `ORDER BY`), plano e tempo; `forced` desliga varredura sequencial, bitmap e sort."""
    async with conn.transaction():
        await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        if forced:
            for statement in FORCE_HNSW:
                await conn.execute(statement)
        started = time.perf_counter()
        rows = await conn.fetch(sql, *args)
        elapsed = (time.perf_counter() - started) * 1000
        text = await conn.fetchval("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, *args)
    return [r["id"] for r in rows], json.loads(text), elapsed


def overlap(exact: list[int], other: list[int]) -> float:
    """Fração dos ids da consulta exata que a outra também devolve."""
    return 1.0 if not exact else len(set(exact) & set(other)) / len(exact)


async def run_sql(args: argparse.Namespace) -> dict:
    import asyncpg

    from artigo2md.indexing.normalize import normalize_text

    env_path = os.environ.get("ARTIGO2MD_STACK_ENV", "").strip()
    if not env_path:
        raise SystemExit("Defina ARTIGO2MD_STACK_ENV com o arquivo de ambiente da stack ISOLADA.")
    values = {}
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    port = int(values["ARTIGO2MD_POSTGRES_PORT"])
    check_db_port(port)
    state, manifest = search.load_state(args.state, args.corpus)
    pid = state["project_id"]
    probe = RpcProbe(args.token)
    vectors: dict[str, list[float]] = {}
    try:
        for q in manifest["queries"]:
            _, body = probe.call("embed_query", probe.embed_message(q["query"]))
            vectors[q["id"]] = [float(x) for x in probe.contract.decode_embedding(body["embedding"], 768)]
    finally:
        probe.close()
    conn = await asyncpg.connect(host="127.0.0.1", port=port, user=values["POSTGRES_USER"],
                                 password=values["POSTGRES_PASSWORD"], database=values["POSTGRES_DB"])
    try:
        model_id = await conn.fetchval("SELECT id FROM embedding_models ORDER BY id LIMIT 1")
        per_project = [dict(r) for r in await conn.fetch(
            "SELECT project_id, count(*) AS chunks, count(DISTINCT document_id) AS documents FROM chunks "
            "GROUP BY project_id ORDER BY project_id")]
        total_chunks = await conn.fetchval("SELECT count(*) FROM chunks")
        rows = []
        for q in manifest["queries"]:
            literal = vector_literal(vectors[q["id"]])
            row = {"id": q["id"], "kind": q["kind"]}
            for name, sql, params, iterative in (
                ("vector", VECTOR_SQL, [literal, pid, model_id, 50, None], True),
                ("text", TEXT_SQL, [pid, normalize_text(q["query"]), model_id, 50, None], False),
            ):
                explain = await _explain(conn, sql, params, iterative)
                row[name] = {"execution_ms": execution_ms(explain), "planning_ms": planning_ms(explain),
                             "hnsw": uses_index(explain, HNSW_INDEX), "gin": uses_index(explain, GIN_INDEX),
                             "nodes": node_types(explain)}
            rows.append(row)
        # Plano da vetorial uma vez por projeto populado, e a mesma consulta com o HNSW desligado do planejador.
        by_project = []
        sample_vector = vector_literal(vectors[manifest["queries"][0]["id"]])
        for item in per_project:
            explain = await _explain(conn, VECTOR_SQL, [sample_vector, item["project_id"], model_id, 50, None], True)
            by_project.append({"project_id": item["project_id"], "chunks": item["chunks"],
                               "execution_ms": execution_ms(explain), "hnsw": uses_index(explain, HNSW_INDEX),
                               "nodes": node_types(explain)})
        forced = []
        for item in per_project:
            for q in manifest["queries"]:
                literal = vector_literal(vectors[q["id"]])
                params = [literal, item["project_id"], model_id, 50, None]
                exact_ids, exact_plan, exact_ms = await _ids(conn, VECTOR_SQL, params, False)
                hnsw_ids, hnsw_plan, hnsw_ms = await _ids(conn, VECTOR_SQL, params, True)
                forced.append({"project_id": item["project_id"], "query_id": q["id"], "exact_count": len(exact_ids),
                               "hnsw_count": len(hnsw_ids), "overlap": overlap(exact_ids, hnsw_ids),
                               "exact_ms": exact_ms, "hnsw_ms": hnsw_ms,
                               "exact_uses_hnsw": uses_index(exact_plan, HNSW_INDEX),
                               "forced_uses_hnsw": uses_index(hnsw_plan, HNSW_INDEX)})
        server_version = await conn.fetchval("SHOW server_version")
        vector_version = await conn.fetchval("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        index_def = await conn.fetchval("SELECT indexdef FROM pg_indexes WHERE indexname = $1", HNSW_INDEX)
    finally:
        await conn.close()
    return {"schema": SCHEMA, "started_at": datetime.now(timezone.utc).isoformat(), "project_id": pid,
            "server_version": server_version, "pgvector_version": vector_version, "hnsw_index_definition": index_def,
            "chunks_per_project": per_project, "total_chunks": total_chunks, "rows": rows,
            "vector_by_project": by_project, "forced_hnsw": forced}


def command_sql(args: argparse.Namespace) -> int:
    raw = asyncio.run(run_sql(args))
    Path(args.out).write_text(json.dumps(raw, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(raw['rows'])} consultas explicadas; {raw['total_chunks']} trechos no banco")
    return 0


# ══ relatórios ════════════════════════════════════════════════════════════════════════════════════
def _ms(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}"


def _s(stat: dict, key: str, scale: float = 1.0) -> str:
    return "—" if stat.get("n", 0) == 0 else f"{stat[key] * scale:.1f}"


def render_rpc_report(raw: dict) -> str:
    lines = ["# Espera de uma consulta atrás de lotes de indexação (tarefa 12.2.3)", "",
             "Gerado por `tools/measure_index_internals.py report-rpc` a partir de `rpc-wait-measurement.raw.json`; "
             "cada número vem do bruto. Tempo = do envio do pedido RPC até a resposta, com sondagem de "
             f"{TIGHT_POLL * 1000:.0f} ms, em milissegundos.", "",
             f"Carga: {raw['samples']} pedidos por tipo e cenário; cenário `behind_batches` = {raw['backlog_batches']} lotes "
             f"de {raw['chunks_per_batch']} trechos de {raw['chunk_chars']} caracteres publicados logo antes de cada pedido; "
             f"`rerank` com {raw['rerank_passages']} passagens.", "",
             "| Cenário | Tipo | n | sem resposta | mín (ms) | mediana (ms) | p95 (ms) | máx (ms) | fila de lotes no envio (mín–máx) |",
             "|---|---|---:|---:|---:|---:|---:|---:|---|"]
    for scenario in ("idle", "behind_batches"):
        for kind in ("embed_query", "rerank"):
            rows = [r for r in raw["rows"] if r["scenario"] == scenario and r["kind"] == kind]
            ok = [r["seconds"] for r in rows if r["seconds"] is not None]
            stat = search.summarize(ok)
            backlog = [r["backlog_at_send"] for r in rows]
            lines.append(f"| {scenario} | {kind} | {len(rows)} | {len(rows) - len(ok)} | {_s(stat, 'min', 1000)} | "
                         f"{_s(stat, 'median', 1000)} | {_s(stat, 'p95', 1000)} | {_s(stat, 'max', 1000)} | "
                         f"{min(backlog)}–{max(backlog)} |")
    lines.append("")
    return "\n".join(lines)


def render_sql_report(raw: dict) -> str:
    lines = ["# Tempo das consultas SQL e custo do HNSW com filtro por projeto (tarefas 12.2.4 e 12.5)", "",
             "Gerado por `tools/measure_index_internals.py report-sql` a partir de `sql-measurement.raw.json`; cada número "
             "vem do bruto. `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` de cópia das consultas do repositório, com os "
             "vetores reais das consultas de referência (worker por RPC), 50 candidatos, `hnsw.iterative_scan = "
             "relaxed_order` na vetorial.", "",
             f"- Postgres `{raw['server_version']}`, pgvector `{raw['pgvector_version']}`; índice: `{raw['hnsw_index_definition']}`",
             f"- Trechos no banco: {raw['total_chunks']} no total; por projeto: "
             + "; ".join(f"projeto {p['project_id']}: {p['chunks']} trechos em {p['documents']} documentos"
                         for p in raw["chunks_per_project"]) + ".",
             f"- Consultas explicadas (projeto {raw['project_id']}): {len(raw['rows'])}.", "",
             "| Consulta | n | mín (ms) | mediana (ms) | p95 (ms) | máx (ms) | usa o índice |",
             "|---|---:|---:|---:|---:|---:|---|"]
    for name, index_key in (("vector", "hnsw"), ("text", "gin")):
        values = [r[name]["execution_ms"] for r in raw["rows"]]
        stat = search.summarize(values)
        used = sum(1 for r in raw["rows"] if r[name][index_key])
        label = "HNSW" if name == "vector" else "GIN"
        lines.append(f"| {name} | {stat['n']} | {_s(stat, 'min')} | {_s(stat, 'median')} | {_s(stat, 'p95')} | "
                     f"{_s(stat, 'max')} | {label} em {used} de {len(raw['rows'])} |")
    lines += ["", "## Consulta vetorial por projeto populado (mesmo vetor, filtro `project_id`)", "",
              "| Projeto | Trechos | Execução (ms) | Usa HNSW | Nós do plano |", "|---:|---:|---:|---|---|"]
    for item in raw["vector_by_project"]:
        lines.append(f"| {item['project_id']} | {item['chunks']} | {_ms(item['execution_ms'])} | "
                     f"{'sim' if item['hnsw'] else 'não'} | {'; '.join(item['nodes'])} |")
    if raw.get("forced_hnsw"):
        lines += ["", "## HNSW forçado × plano escolhido pelo Postgres (50 candidatos, filtro `project_id`)", "",
                  "Forçado = `enable_seqscan`, `enable_bitmapscan` e `enable_sort` desligados na transação. Sobreposição = "
                  "fração dos ids da consulta exata (plano escolhido) que a forçada também devolve.", "",
                  "| Projeto | Consultas | HNSW usado (escolhido) | HNSW usado (forçado) | Devolvidos exata (mín) | "
                  "Devolvidos HNSW (mín) | Sobreposição média | Sobreposição mín | Exata mediana (ms) | Exata máx (ms) | "
                  "HNSW mediana (ms) | HNSW máx (ms) |",
                  "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for pid in sorted({r["project_id"] for r in raw["forced_hnsw"]}):
            rs = [r for r in raw["forced_hnsw"] if r["project_id"] == pid]
            lines.append(
                f"| {pid} | {len(rs)} | {sum(r['exact_uses_hnsw'] for r in rs)} | {sum(r['forced_uses_hnsw'] for r in rs)} | "
                f"{min(r['exact_count'] for r in rs)} | {min(r['hnsw_count'] for r in rs)} | "
                f"{statistics.mean(r['overlap'] for r in rs):.3f} | {min(r['overlap'] for r in rs):.3f} | "
                f"{statistics.median(r['exact_ms'] for r in rs):.2f} | {max(r['exact_ms'] for r in rs):.2f} | "
                f"{statistics.median(r['hnsw_ms'] for r in rs):.2f} | {max(r['hnsw_ms'] for r in rs):.2f} |")
    nodes = {}
    for r in raw["rows"]:
        for name in ("vector", "text"):
            key = (name, " > ".join(r[name]["nodes"]))
            nodes[key] = nodes.get(key, 0) + 1
    lines += ["", "## Planos observados nas consultas de referência", "", "| Consulta | Ocorrências | Plano (nós) |", "|---|---:|---|"]
    for (name, plan), count in sorted(nodes.items()):
        lines.append(f"| {name} | {count} | {plan} |")
    lines.append("")
    return "\n".join(lines)


def command_report_rpc(args: argparse.Namespace) -> int:
    text = render_rpc_report(json.loads(Path(args.raw).read_text(encoding="utf-8")))
    Path(args.out).write_text(text, encoding="utf-8") if args.out else sys.stdout.write(text)
    return 0


def command_report_sql(args: argparse.Namespace) -> int:
    text = render_sql_report(json.loads(Path(args.raw).read_text(encoding="utf-8")))
    Path(args.out).write_text(text, encoding="utf-8") if args.out else sys.stdout.write(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    rw = sub.add_parser("rpc-wait")
    rw.add_argument("--token", required=True)
    rw.add_argument("--out", required=True)
    rw.add_argument("--samples", type=int, default=30)
    rw.add_argument("--backlog-batches", type=int, default=10)
    rw.set_defaults(func=command_rpc_wait)
    sq = sub.add_parser("sql")
    sq.add_argument("--state", required=True)
    sq.add_argument("--corpus")
    sq.add_argument("--token", required=True)
    sq.add_argument("--out", required=True)
    sq.set_defaults(func=command_sql)
    for name, func in (("report-rpc", command_report_rpc), ("report-sql", command_report_sql)):
        rp = sub.add_parser(name)
        rp.add_argument("raw")
        rp.add_argument("--out")
        rp.set_defaults(func=func)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
