#!/usr/bin/env python3
"""Medição do índice e da busca contra a stack ISOLADA (tarefas 12.2 a 12.5 de `document-index`).

Fora do pacote instalado. Fala só com a API local da medição (`tools/isolated_api.py`, 127.0.0.1; as portas 8778,
5432 e 5672 da stack do operador são recusadas) por HTTP. Subcomandos:

    provision --corpus DIR --api URL --project NOME --out ESTADO.json [--docs N]
        cria o projeto, a fonte e os documentos, converte (worker de conversão do broker isolado), confere cada agulha
        no Markdown, indexa (amostra + carga completa) e grava o estado do índice (contagens como a API as devolve)
    latency --state ESTADO.json --api URL --out BRUTO.json [--passes N]
        executa as consultas de referência em sequência e com 1 a 4 clientes simultâneos (12.2.1 a 12.2.4)
    quality --state ESTADO.json --api URL --out BRUTO.json
        posição da página certa por consulta: híbrida com reordenação, só por sentido e só por palavra exata, e grade
        de k (fusão) e N (reordenação) (12.4.2, 12.4.3, 12.4.5)
    report-latency / report-quality BRUTO.json... --out REL.md
        relatórios gerados SÓ do bruto (nenhuma medida digitada à mão)
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

SCHEMA = 1
OPERATOR_PORTS = {5432, 5672, 8778}
PAGE_MARKER = "<!-- artigo2md:page="
ACTIVE_STATUSES = ("pending", "running", "queued")


# ══ funções puras (cobertas por tests/test_measure_index_search.py) ═══════════════════════════════
def check_api_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.port is None:
        raise SystemExit("Recusado: use http://127.0.0.1:<porta> (a API local da medição).")
    if parsed.port in OPERATOR_PORTS:
        raise SystemExit(f"Recusado: a porta {parsed.port} é de um serviço da stack do operador.")
    return f"http://127.0.0.1:{parsed.port}"


def percentile(values: list[float], fraction: float) -> float:
    """Percentil por posição mais próxima (sem interpolação): o `ceil(n × fração)`-ésimo menor valor."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def summarize(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {"n": len(values), "min": min(values), "median": statistics.median(values), "p95": percentile(values, 0.95),
            "max": max(values)}


def split_pages(markdown: str) -> dict[int, str]:
    """Texto de cada página pelo marcador `<!-- artigo2md:page=N -->`."""
    pages: dict[int, str] = {}
    parts = markdown.split(PAGE_MARKER)
    for part in parts[1:]:
        number, _, rest = part.partition("-->")
        if number.strip().isdigit():
            pages[int(number)] = rest
    return pages


def needle_probe(query: dict) -> str:
    """Trecho que identifica a agulha no Markdown: o termo exato, ou o começo do parágrafo temático."""
    return query.get("term") or query["text"][:60]


def needle_found(query: dict, markdown: str) -> bool:
    return needle_probe(query) in split_pages(markdown).get(query["page"], "")


def covers(result: dict, document_id: int, page: int) -> bool:
    if result["document_id"] != document_id or result.get("page_kind") == "unknown":
        return False
    start, end = result.get("page_start"), result.get("page_end")
    return start is not None and end is not None and start <= page <= end


def position_of(results: list[dict], document_id: int, page: int) -> int | None:
    """Posição (1-based) do primeiro resultado que cobre a página certa; `None` se não aparece."""
    for index, result in enumerate(results, start=1):
        if covers(result, document_id, page):
            return index
    return None


def part_ranking(results: list[dict], part: str) -> list[dict]:
    """Ranking de UMA parte reconstruído das pontuações do resultado fundido (`semantic` ou `keyword`)."""
    scored = [r for r in results if r["scores"].get(part) is not None]
    return sorted(scored, key=lambda r: -r["scores"][part])


def rrf_order(results: list[dict], k: int) -> list[dict]:
    """Reciprocal Rank Fusion recalculada com outro `k` sobre as duas partes reconstruídas do mesmo resultado."""
    score: dict[int, float] = {}
    by_id = {r["chunk_id"]: r for r in results}
    for part in ("semantic", "keyword"):
        for rank, item in enumerate(part_ranking(results, part), start=1):
            score[item["chunk_id"]] = score.get(item["chunk_id"], 0.0) + 1.0 / (k + rank)
    return [by_id[i] for i in sorted(score, key=lambda i: (-score[i], i))]


def top_hit_rate(positions: list[int | None], top: int) -> float:
    return 0.0 if not positions else sum(1 for p in positions if p is not None and p <= top) / len(positions)


# ══ cliente HTTP (impuro) ═════════════════════════════════════════════════════════════════════════
class Api:
    def __init__(self, base: str):
        self.base = check_api_url(base) + "/v1"

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | None, float]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.base + path, method=method, data=data,
                                         headers={"Content-Type": "application/json"})
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                payload = response.read()
                status = response.status
        except urllib.error.HTTPError as exc:
            payload, status = exc.read(), exc.code
        elapsed = time.monotonic() - started
        return status, (json.loads(payload) if payload else None), elapsed

    def ok(self, method: str, path: str, body: dict | None = None) -> dict:
        status, payload, _ = self.call(method, path, body)
        if not 200 <= status < 300:
            code = (payload or {}).get("code") if isinstance(payload, dict) else None
            raise SystemExit(f"{method} {path} devolveu {status} ({code}).")
        return payload or {}


def wait_for(predicate, what: str, timeout: float, interval: float = 2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise SystemExit(f"Tempo esgotado esperando {what}.")


# ══ provision ═════════════════════════════════════════════════════════════════════════════════════
def command_provision(args: argparse.Namespace) -> int:
    api = Api(args.api)
    corpus = Path(args.corpus).resolve()
    manifest = json.loads((corpus / "manifesto.json").read_text(encoding="utf-8"))
    names = [d["name"] for d in manifest["documents"]][: args.docs] if args.docs else [
        d["name"] for d in manifest["documents"]]
    if not args.docs:
        names.append(manifest["stuffed_document"]["name"])
    started = time.monotonic()
    project = api.ok("POST", "/projects", {"name": args.project})
    pid = project["id"]
    paths = [str(corpus / n) for n in names]
    created = api.ok("POST", f"/projects/{pid}/sources",
                     {"kind": "folder", "mode": "in_place", "path": str(corpus), "documents": paths})
    ids = {Path(d["path"]).name: d["id"] for d in created["documents"]["created"]}
    t_convert = time.monotonic()
    api.ok("POST", f"/projects/{pid}/jobs", {"not_processed": True})

    def converted():
        docs = api.ok("GET", f"/projects/{pid}/documents")["documents"]
        return docs if all(d["status"] not in ACTIVE_STATUSES for d in docs) else None

    docs = wait_for(converted, "a conversão dos documentos", args.timeout)
    convert_seconds = time.monotonic() - t_convert
    failed = [Path(d["path"]).name for d in docs if d["status"] != "succeeded"]
    # Confere cada agulha (documentos do projeto) no Markdown convertido, na página prevista.
    markdown = {Path(d["path"]).name: Path(d["last_result"]["markdown_path"]).read_text(encoding="utf-8")
                for d in docs if d["status"] == "succeeded"}
    checks = []
    for query in manifest["queries"]:
        if query["document"] in markdown:
            checks.append({"id": query["id"], "found_on_expected_page": needle_found(query, markdown[query["document"]])})
    for case in manifest["stuffed_cases"] if not args.docs else []:
        text = split_pages(markdown.get(case["document"], "")).get(case["page"], "")
        checks.append({"id": f"recheado-{case['kind']}", "found_on_expected_page": case["term"] in text})
    t_index = time.monotonic()
    sample = api.ok("POST", f"/projects/{pid}/index/sample", {})

    def sample_done():
        data = api.ok("GET", f"/projects/{pid}/index/sample")
        return data if data["finished"] else None

    sample_result = wait_for(sample_done, "a amostra", args.timeout)
    full = None
    if not sample.get("is_full_load"):
        full = api.ok("POST", f"/projects/{pid}/index/full-load", {"confirm": True, "sample_request_id": sample["request_id"]})

    def settled():
        status = api.ok("GET", f"/projects/{pid}/index")
        c = status["counts"]
        return status if status["current_request"] is None and c["pending"] == 0 and c["in_progress"] == 0 else None

    status = wait_for(settled, "o fim da indexação", args.timeout)
    index_seconds = time.monotonic() - t_index
    state = {"schema": SCHEMA, "created_at": datetime.now(timezone.utc).isoformat(), "project_id": pid,
             "project_name": args.project, "corpus": str(corpus), "documents_requested": len(names), "document_ids": ids,
             "convert_seconds": round(convert_seconds, 1), "index_seconds": round(index_seconds, 1),
             "conversion_failed": failed, "needle_checks": checks, "sample": sample, "sample_result": sample_result,
             "full_load": full, "index_status": status}
    Path(args.out).write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    c = status["counts"]
    print(f"projeto {pid}: documentos={c['total']} indexados={c['indexed']} falhos={c['failed']} "
          f"trechos={status['searchable_chunks']} (total {time.monotonic() - started:.0f} s)")
    return 1 if failed or c["failed"] or not all(x["found_on_expected_page"] for x in checks) else 0


# ══ consultas ═════════════════════════════════════════════════════════════════════════════════════
def search(api: Api, pid: int, query: str, limit: int = 10, rerank_top_n: int | None = None) -> tuple[int, dict | None, float]:
    body: dict = {"query": query, "limit": limit}
    if rerank_top_n is not None:
        body["rerank_top_n"] = rerank_top_n
    return api.call("POST", f"/projects/{pid}/search", body)


def load_state(path: str, corpus: str | None = None) -> tuple[dict, dict]:
    state = json.loads(Path(path).read_text(encoding="utf-8"))
    corpus_dir = Path(corpus or state["corpus"])
    return state, json.loads((corpus_dir / "manifesto.json").read_text(encoding="utf-8"))


def timed_pass(api: Api, pid: int, queries: list[dict], label: str, worker_id: int = 0) -> list[dict]:
    rows = []
    for q in queries:
        status, payload, seconds = search(api, pid, q["query"])
        row = {"label": label, "worker": worker_id, "query_id": q["id"], "status": status, "seconds": round(seconds, 4)}
        if status == 200 and payload:
            row.update(results=len(payload["results"]), keyword=payload["keyword"], semantic=payload["semantic"],
                       rerank=payload["rerank"], warnings=len(payload["warnings"]))
        elif payload:
            row["code"] = payload.get("code")
        rows.append(row)
    return rows


def command_latency(args: argparse.Namespace) -> int:
    api = Api(args.api)
    state, manifest = load_state(args.state, args.corpus)
    pid = state["project_id"]
    queries = manifest["queries"]
    raw = {"schema": SCHEMA, "started_at": datetime.now(timezone.utc).isoformat(), "project_id": pid,
           "index_status": state["index_status"], "queries": len(queries), "passes": args.passes, "scenarios": []}
    raw["warmup"] = timed_pass(api, pid, queries, "warmup")  # aquece o modelo e o plano; registrado, fora do p95
    sequential = []
    for n in range(args.passes):
        sequential += timed_pass(api, pid, queries, f"sequential-{n + 1}")
    raw["scenarios"].append({"name": "sequential", "clients": 1, "rows": sequential})
    for clients in args.clients:
        rows: list[dict] = []
        lock = threading.Lock()

        def work(worker_id: int) -> None:
            out = []
            for n in range(args.concurrent_passes):
                out += timed_pass(api, pid, queries, f"clients{clients}-{n + 1}", worker_id)
            with lock:
                rows.extend(out)

        threads = [threading.Thread(target=work, args=(i,)) for i in range(clients)]
        started = time.monotonic()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        raw["scenarios"].append({"name": f"clients-{clients}", "clients": clients, "rows": rows,
                                 "wall_seconds": round(time.monotonic() - started, 2)})
    Path(args.out).write_text(json.dumps(raw, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    ok = [r["seconds"] for r in sequential if r["status"] == 200]
    print(f"sequencial: n={len(ok)} p95={percentile(ok, 0.95):.3f} s")
    return 0


def command_quality(args: argparse.Namespace) -> int:
    api = Api(args.api)
    state, manifest = load_state(args.state, args.corpus)
    pid = state["project_id"]
    ids = state["document_ids"]
    rows = []
    for q in manifest["queries"]:
        doc_id = ids[q["document"]]
        row = {"id": q["id"], "kind": q["kind"], "lang": q["lang"], "query": q["query"], "document": q["document"],
               "document_id": doc_id, "page": q["page"]}
        status, payload, _ = search(api, pid, q["query"], limit=50, rerank_top_n=0)  # fusão pura, com as duas pontuações
        row["status_fused"] = status
        if status == 200:
            res = payload["results"]
            row["fused_count"] = len(res)
            row["pos_hybrid_no_rerank"] = position_of(res, doc_id, q["page"])
            row["pos_semantic_only"] = position_of(part_ranking(res, "semantic"), doc_id, q["page"])
            row["pos_keyword_only"] = position_of(part_ranking(res, "keyword"), doc_id, q["page"])
            row["pos_by_k"] = {str(k): position_of(rrf_order(res, k), doc_id, q["page"]) for k in args.ks}
            row["warnings"] = payload["warnings"]
        row["pos_by_n"] = {}
        for n in args.ns:
            status_n, payload_n, _ = search(api, pid, q["query"], limit=50, rerank_top_n=n)
            row["pos_by_n"][str(n)] = position_of(payload_n["results"], doc_id, q["page"]) if status_n == 200 else None
            if n == args.default_n and status_n == 200:
                row["rerank_state"] = payload_n["rerank"]
        status_d, payload_d, _ = search(api, pid, q["query"])  # parâmetros padrão da API (limit 10, N 20)
        row["status_default"] = status_d
        if status_d == 200:
            row["default_returned"] = len(payload_d["results"])
            row["pos_default"] = position_of(payload_d["results"], doc_id, q["page"])
        rows.append(row)
    stuffed = []
    for case in manifest["stuffed_cases"]:
        q = next(x for x in manifest["queries"] if x["id"] == case["true_query_id"])
        status, payload, _ = search(api, pid, q["query"], limit=50, rerank_top_n=args.default_n)
        entry = {"kind": case["kind"], "term": case["term"], "repeats": case["repeats"], "status": status}
        if status == 200:
            res = payload["results"]
            entry["pos_true_page"] = position_of(res, ids[q["document"]], q["page"])
            entry["pos_stuffed_page"] = position_of(res, ids.get(case["document"], -1), case["page"])
            entry["top_document"] = res[0]["document_name"] if res else None
        stuffed.append(entry)
    raw = {"schema": SCHEMA, "started_at": datetime.now(timezone.utc).isoformat(), "project_id": pid,
           "index_status": state["index_status"], "ks": args.ks, "ns": args.ns, "default_n": args.default_n,
           "rows": rows, "stuffed": stuffed}
    Path(args.out).write_text(json.dumps(raw, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(rows)} consultas medidas")
    return 0


# ══ relatórios (gerados SÓ dos brutos) ═══════════════════════════════════════════════════════════
TARGET_SECONDS = 2.0  # SC-003: 95% das buscas em até 2 s
TARGET_FRACTION = 0.95
SC001_TARGET = 0.80  # SC-001: página certa entre os 5 primeiros em pelo menos 80% das consultas
EXACT_KINDS = ("acronym", "table", "name")


def machine_info() -> dict:
    """Dados do computador de referência, MEDIDOS agora pelos comandos citados (nada digitado à mão)."""
    import platform
    import subprocess

    def run(*cmd: str) -> str:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    return {"hw_model": run("sysctl", "-n", "hw.model"), "hw_memsize_bytes": run("sysctl", "-n", "hw.memsize"),
            "cpu": run("sysctl", "-n", "machdep.cpu.brand_string"), "sw_vers": run("sw_vers"),
            "machine": platform.machine(), "python": platform.python_version()}


def _ok_seconds(rows: list[dict]) -> list[float]:
    return [r["seconds"] for r in rows if r["status"] == 200]


def render_latency_report(raw: dict) -> str:
    out = ["# Latência da busca (SC-003, tarefa 12.2)", "",
           "Gerado por `tools/measure_index_search.py report-latency` a partir dos brutos `search-latency-*.raw.json`; "
           "cada número vem do bruto, sem valor digitado à mão. Tempo = do envio do `POST /v1/projects/{id}/search` "
           "até o fim da resposta, medido pelo cliente em 127.0.0.1, em segundos; parâmetros padrão da API "
           "(`limit` 10, reordenação dos 20 primeiros).", "",
           f"Projeto de referência {raw['project_id']}: {raw['index_status']['counts']['indexed']} documentos indexados, "
           f"{raw['index_status']['searchable_chunks']} trechos pesquisáveis (como contados por `GET /index`). "
           f"{raw['queries']} consultas de referência; {raw['passes']} passagens sequenciais depois de 1 de aquecimento "
           "(registrada, fora das estatísticas).", "",
           "| Cenário | Pedidos | 200 | Outros (código: n) | mín | mediana | p95 | máx | ≤ 2 s |", "|---|---:|---:|---|---:|---:|---:|---:|---:|"]
    warm = _ok_seconds(raw["warmup"])
    verdict = []
    for scenario in raw["scenarios"]:
        rows = scenario["rows"]
        ok = _ok_seconds(rows)
        others: dict[str, int] = {}
        for r in rows:
            if r["status"] != 200:
                key = f"{r['status']} {r.get('code', '')}".strip()
                others[key] = others.get(key, 0) + 1
        stat = summarize(ok)
        within = sum(1 for x in ok if x <= TARGET_SECONDS) / len(rows) if rows else 0.0
        out.append(f"| {scenario['name']} | {len(rows)} | {len(ok)} | {', '.join(f'{k}: {v}' for k, v in others.items()) or '—'} | "
                   f"{stat.get('min', 0):.3f} | {stat.get('median', 0):.3f} | {stat.get('p95', 0):.3f} | "
                   f"{stat.get('max', 0):.3f} | {within * 100:.1f}% |")
        verdict.append((scenario["name"], within, stat.get("p95")))
    seq = next(s for s in raw["scenarios"] if s["name"] == "sequential")
    seq_ok = _ok_seconds(seq["rows"])
    within_seq = sum(1 for x in seq_ok if x <= TARGET_SECONDS) / len(seq["rows"])
    out += ["", f"Aquecimento (1 passagem): n={len(warm)}, máx {max(warm):.3f} s." if warm else "", "",
            "## Veredito frente a SC-003 (cenário sequencial, 1 cliente)", "",
            f"- Fração das buscas em até {TARGET_SECONDS:g} s: **{within_seq * 100:.1f}%** (meta: {TARGET_FRACTION * 100:.0f}%); "
            f"p95 = **{percentile(seq_ok, 0.95):.3f} s**.",
            f"- Meta {'ATINGIDA' if within_seq >= TARGET_FRACTION else 'NÃO ATINGIDA'} neste projeto de referência.", "",
            "## Estado das partes da busca nas respostas 200", ""]
    parts: dict[tuple, int] = {}
    for scenario in raw["scenarios"]:
        for r in scenario["rows"]:
            if r["status"] == 200:
                key = (r["keyword"], r["semantic"], r["rerank"], r["warnings"] > 0)
                parts[key] = parts.get(key, 0) + 1
    out += ["| keyword | semantic | rerank | com aviso | respostas |", "|---|---|---|---|---:|"]
    for (kw, sem, rr, warn), count in sorted(parts.items()):
        out.append(f"| {kw} | {sem} | {rr} | {'sim' if warn else 'não'} | {count} |")
    out += ["", "Limite da medição: projeto sintético (ver `reference-project.md`), uma máquina, um cliente local; os cenários "
            "com 2, 3 e 4 clientes simultâneos mostram o efeito do semáforo e da espera por vaga, não uso real.", ""]
    return "\n".join(out)


def _rates(positions: list[int | None]) -> dict:
    return {top: top_hit_rate(positions, top) for top in (1, 3, 5, 10)}


def render_quality_report(raw: dict) -> str:
    rows = raw["rows"]
    groups = {"todas": rows, "paráfrase (sentido)": [r for r in rows if r["kind"] == "paraphrase"],
              "termo exato": [r for r in rows if r["kind"] in EXACT_KINDS]}
    methods = (("híbrida com reordenação (padrão da API, limit 10)", "pos_default"),
               ("híbrida com reordenação (N=20, limit 50)", ("pos_by_n", "20")),
               ("híbrida sem reordenação (fusão, N=0)", "pos_hybrid_no_rerank"),
               ("só por sentido (ranking reconstruído das pontuações)", "pos_semantic_only"),
               ("só por palavra exata (ranking reconstruído das pontuações)", "pos_keyword_only"))

    def pos(row: dict, key) -> int | None:
        return row[key] if isinstance(key, str) else row[key[0]].get(key[1])

    out = ["# Qualidade da busca (SC-001, SC-002; tarefa 12.4)", "",
           "Gerado por `tools/measure_index_search.py report-quality` a partir de `search-quality-measurement.raw.json`; "
           "cada número vem do bruto. A página certa de cada consulta é conhecida por construção "
           "(`tools/measure_index_corpus.py`); posição = do primeiro resultado que cobre a página certa do documento certo.", "",
           f"Projeto {raw['project_id']}: {raw['index_status']['counts']['indexed']} documentos, "
           f"{raw['index_status']['searchable_chunks']} trechos. {len(rows)} consultas "
           f"({len(groups['paráfrase (sentido)'])} por paráfrase, {len(groups['termo exato'])} por termo exato).", ""]
    out += ["## Consultas com a página certa entre os N primeiros", "",
            "| Método | Grupo | top-1 | top-3 | top-5 | top-10 |", "|---|---|---:|---:|---:|---:|"]
    for label, key in methods:
        for gname, grows in groups.items():
            r = _rates([pos(x, key) for x in grows])
            out.append(f"| {label} | {gname} | {r[1] * 100:.1f}% | {r[3] * 100:.1f}% | {r[5] * 100:.1f}% | {r[10] * 100:.1f}% |")
    all_rows = groups["todas"]
    hybrid5 = top_hit_rate([pos(x, "pos_default") for x in all_rows], 5)
    sem5 = top_hit_rate([x["pos_semantic_only"] for x in all_rows], 5)
    kw5 = top_hit_rate([x["pos_keyword_only"] for x in all_rows], 5)
    exact_rows = groups["termo exato"]
    found = sum(1 for x in exact_rows if x.get("pos_default") is not None)
    out += ["", "## Veredito", "",
            f"- SC-001 (≥ {SC001_TARGET * 100:.0f}% com a página certa entre os 5 primeiros): híbrida com reordenação "
            f"**{hybrid5 * 100:.1f}%** — {'ATINGIDA' if hybrid5 >= SC001_TARGET else 'NÃO ATINGIDA'}.",
            f"- SC-001 (híbrida ≥ cada parte isolada, top-5): híbrida {hybrid5 * 100:.1f}% × só sentido {sem5 * 100:.1f}% × só palavra "
            f"exata {kw5 * 100:.1f}% — {'ATINGIDA' if hybrid5 >= sem5 and hybrid5 >= kw5 else 'NÃO ATINGIDA'}.",
            f"- SC-002 (100% dos termos exatos entre os resultados devolvidos, limit 10): **{found} de {len(exact_rows)}** "
            f"({found / len(exact_rows) * 100:.1f}%) — {'ATINGIDA' if found == len(exact_rows) else 'NÃO ATINGIDA'}.", ""]
    misses = [x for x in all_rows if x.get("pos_default") is None or x["pos_default"] > 5]
    out += ["Consultas fora do top-5 na busca padrão: " + (", ".join(
        f"{x['id']} ({x['kind']}, {x['lang']}; padrão {x.get('pos_default')}; sentido {x['pos_semantic_only']}; "
        f"palavra {x['pos_keyword_only']})" for x in misses) or "nenhuma") + ".", ""]
    out += ["## Grade de k (fusão RRF recalculada sobre as duas partes reconstruídas, limit 50)", "",
            "| k | top-1 | top-5 | top-10 |", "|---:|---:|---:|---:|"]
    for k in raw["ks"]:
        r = _rates([x["pos_by_k"][str(k)] for x in all_rows])
        out.append(f"| {k} | {r[1] * 100:.1f}% | {r[5] * 100:.1f}% | {r[10] * 100:.1f}% |")
    if "60" in {str(k) for k in raw["ks"]}:
        same = sum(1 for x in all_rows if x["pos_by_k"].get("60") == x["pos_hybrid_no_rerank"])
        out += ["", f"Conferência da recomputação: com k = 60 (o da API) ela coincide com a posição da fusão real (N = 0) em "
                f"{same} de {len(all_rows)} consultas (a causa de uma eventual diferença não foi investigada)."]
    out += ["", "## Grade de N (reordenação dos N primeiros da fusão, limit 50)", "",
            "| N | top-1 | top-5 | top-10 |", "|---:|---:|---:|---:|"]
    for n in raw["ns"]:
        r = _rates([x["pos_by_n"][str(n)] for x in all_rows])
        out.append(f"| {n} | {r[1] * 100:.1f}% | {r[5] * 100:.1f}% | {r[10] * 100:.1f}% |")
    out += ["", "## Caso observacional: documento recheado de palavras-chave (tarefa 12.4.5, sem requisito de mitigação)", "",
            "Documento extra com uma página que repete o termo exato de uma consulta-agulha muitas vezes; a página "
            "legítima tem o termo uma vez. Só observação (decisão do operador, dec-036/CHK018).", "",
            "| Termo | Repetições na página recheada | Posição da página legítima | Posição da página recheada | 1º documento |",
            "|---|---:|---:|---:|---|"]
    for case in raw["stuffed"]:
        out.append(f"| `{case['term']}` ({case['kind']}) | {case['repeats']} | {case.get('pos_true_page')} | "
                   f"{case.get('pos_stuffed_page')} | {case.get('top_document')} |")
    out += ["", "Limite da medição: acervo SINTÉTICO (páginas de enchimento sem sentido e 44 agulhas inventadas, "
            "`tools/measure_index_corpus.py`); distratores muito mais fáceis que os de um acervo real, então as taxas "
            "medem o funcionamento do fluxo e a ordem relativa dos métodos, não a qualidade sobre documentos reais do usuário.", ""]
    return "\n".join(out)


def _memsize_text(raw: str) -> str:
    """Memória como o `sysctl` a devolveu; sem valor (fora do macOS, onde o comando não existe), diz que não foi informada."""
    if not raw.isdigit():
        return "não informado pelo comando"
    return f"{raw} bytes ({int(raw) / (1 << 30):.0f} GiB)"


def render_reference_report(states: list[dict], machine: dict) -> str:
    out = ["# Projeto e computador de referência (SC-003, tarefa 12.3)", "",
           "Gerado por `tools/measure_index_search.py report-reference` a partir dos estados gravados por `provision` "
           "(`reference-project.raw.json`); contagens exatamente como `GET /v1/projects/{id}/index` as devolveu. "
           "Método: `research.md`, Decision 8, linha \"Projeto e computador de referência\".", "",
           "## Computador (medido pelos comandos citados, mesmo computador de `docs/specs/conversion-queue/ram-measurement.md`)", "",
           f"- `sysctl -n hw.model`: `{machine['hw_model']}`; `sysctl -n machdep.cpu.brand_string`: `{machine['cpu']}`",
           f"- `sysctl -n hw.memsize`: {_memsize_text(machine['hw_memsize_bytes'])}",
           f"- `sw_vers`: {' | '.join(p.strip() for p in machine['sw_vers'].splitlines())}; Python {machine['python']}, {machine['machine']}", "",
           "## Projetos montados", "",
           "| Projeto | Papel | Documentos pedidos | Documentos (total) | Indexados | Falhos | Trechos pesquisáveis | Conversão (s) | Indexação (s) | Agulhas conferidas no Markdown |",
           "|---|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for item in states:
        c = item["index_status"]["counts"]
        checks = item["needle_checks"]
        out.append(f"| {item['project_id']} (`{item['project_name']}`) | {item.get('role', '')} | {item['documents_requested']} | "
                   f"{c['total']} | {c['indexed']} | {c['failed']} | {item['index_status']['searchable_chunks']} | "
                   f"{item['convert_seconds']} | {item['index_seconds']} | "
                   f"{sum(1 for x in checks if x['found_on_expected_page'])} de {len(checks)} |")
    out += ["", "Fontes: PDFs sintéticos gerados por `tools/measure_index_corpus.py` (texto distinto por página, resposta "
            "conhecida por construção; os PDFs de `tests/make_e2e_pdfs.py` e de `tools/measure_worker_ram.py make-batch` "
            "repetem o mesmo texto em todas as páginas e não servem para saber a página certa), convertidos pelo worker de "
            "conversão e indexados pelo `embed-worker` reais (modelos em MPS), na stack isolada. Nenhum PDF de usuário; nada é "
            "afirmado sobre o acervo real.", ""]
    return "\n".join(out)


def _read(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _emit(text: str, out: str | None) -> None:
    if out:
        Path(out).write_text(text, encoding="utf-8")
        print(f"Relatório gravado em {out}")
    else:
        sys.stdout.write(text)


def command_report_latency(args: argparse.Namespace) -> int:
    _emit("\n---\n\n".join(render_latency_report(_read(path)) for path in args.raw), args.out)
    return 0


def command_report_quality(args: argparse.Namespace) -> int:
    _emit(render_quality_report(_read(args.raw)), args.out)
    return 0


def command_collect_reference(args: argparse.Namespace) -> int:
    """Junta os estados gravados por `provision` e os dados MEDIDOS do computador num único bruto."""
    states = []
    for spec in args.state:
        role, _, path = spec.partition("=")
        item = _read(path)
        item["role"] = role
        item.pop("corpus", None)  # caminho local de trabalho, sem valor no registro
        states.append(item)
    bundle = {"schema": 1, "collected_at": datetime.now(timezone.utc).isoformat(), "machine": machine_info(), "states": states}
    Path(args.out).write_text(json.dumps(bundle, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(states)} projetos no bruto {args.out}")
    return 0


def command_report_reference(args: argparse.Namespace) -> int:
    raw = _read(args.raw)
    _emit(render_reference_report(raw["states"], raw["machine"]), args.out)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    pr = sub.add_parser("provision")
    pr.add_argument("--corpus", required=True)
    pr.add_argument("--api", required=True)
    pr.add_argument("--project", required=True)
    pr.add_argument("--out", required=True)
    pr.add_argument("--docs", type=int, default=0, help="só os N primeiros documentos (0 = todos, com o recheado)")
    pr.add_argument("--timeout", type=float, default=1800.0)
    pr.set_defaults(func=command_provision)
    lt = sub.add_parser("latency")
    lt.add_argument("--state", required=True)
    lt.add_argument("--corpus")
    lt.add_argument("--api", required=True)
    lt.add_argument("--out", required=True)
    lt.add_argument("--passes", type=int, default=5)
    lt.add_argument("--clients", type=int, nargs="*", default=[2, 3, 4])
    lt.add_argument("--concurrent-passes", type=int, default=2)
    lt.set_defaults(func=command_latency)
    ql = sub.add_parser("quality")
    ql.add_argument("--state", required=True)
    ql.add_argument("--corpus")
    ql.add_argument("--api", required=True)
    ql.add_argument("--out", required=True)
    ql.add_argument("--ks", type=int, nargs="*", default=[10, 20, 40, 60, 100])
    ql.add_argument("--ns", type=int, nargs="*", default=[0, 5, 10, 20, 50])
    ql.add_argument("--default-n", type=int, default=20)
    ql.set_defaults(func=command_quality)
    rl = sub.add_parser("report-latency")
    rl.add_argument("raw", nargs="+", help="um ou mais brutos de `latency` (um por projeto)")
    rl.add_argument("--out")
    rl.set_defaults(func=command_report_latency)
    rq = sub.add_parser("report-quality")
    rq.add_argument("raw")
    rq.add_argument("--out")
    rq.set_defaults(func=command_report_quality)
    cr = sub.add_parser("collect-reference")
    cr.add_argument("state", nargs="+", help="PAPEL=caminho/do/estado.json (um por projeto)")
    cr.add_argument("--out", required=True)
    cr.set_defaults(func=command_collect_reference)
    rr = sub.add_parser("report-reference")
    rr.add_argument("raw")
    rr.add_argument("--out")
    rr.set_defaults(func=command_report_reference)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
