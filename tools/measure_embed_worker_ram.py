#!/usr/bin/env python3
"""Medição de RAM do `embed-worker` (FR-043, tarefa 12.1 de `document-index`).

Fora do pacote instalado: o pacote `artigo2md` nunca importa este script. Reaproveita, por caminho, as funções de
amostragem e agregação de `tools/measure_worker_ram.py` (mesma métrica, mesmas regras). Roda à mão, num Mac, contra
um RabbitMQ ISOLADO (nunca o do operador): porta e credenciais vêm de `ARTIGO2MD_STACK_ENV` (arquivo de ambiente da
stack isolada); a porta 5672 é recusada. O worker roda SEMPRE com `--test-scope` (filas `artigo2md.test.<token>.*`).
Subcomandos:

    make-batch --dir PASTA                 gera os PDFs sintéticos do lote de conversão (os mesmos de measure_worker_ram)
    run --batch-dir PASTA --out BRUTO.json mede o worker e grava a saída bruta
    report BRUTO.json... --out REL.md      gera o relatório e a derivação a partir da saída bruta
    derive BRUTO.json...                   só a derivação do mínimo de memória

Protocolo de `run`, repetido `--runs` vezes (cada repetição inicia um worker novo; a dispersão entre repetições
alimenta a margem):

1. `startup`: inicia `artigo2md embed-worker --test-scope TOKEN` e espera o consumidor da fila de lotes (os dois
   modelos são carregados no filho `spawn` antes disso);
2. `idle`: `--idle-seconds` s sem nenhum pedido (modelos carregados, worker ocioso);
3. `load`: publica `--load-batches` lotes `index_batch` de 32 trechos de ~`--chunk-chars` caracteres e, enquanto
   eles drenam, um pedido RPC a cada `--rpc-every` s, alternando `embed_query` e `rerank` (50 passagens);
4. `with_docling`: inicia `artigo2md convert -e docling` sobre os PDFs do lote e, enquanto ele vive, mantém carga
   (rodadas de lotes e RPC) no worker; o consumo do Docling entra na amostra com o papel `docling`;
5. `after`: algumas amostras com a carga encerrada; o worker recebe SIGTERM.

A cada 0,5 s amostra, com `psutil` e `/usr/bin/footprint`, cada processo da árvore do worker (papéis `main`,
`child`, `helper`) e da árvore do `convert` (papel `docling`), mais `available` e `total`. Nenhum valor é estimado.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import secrets
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = 1
SAMPLE_INTERVAL = 0.5
REAL_BROKER_PORT = 5672  # a porta do RabbitMQ do operador: nunca usada por esta ferramenta
MARGIN_STEP = 0.05
PHASES = ("startup", "idle", "load", "with_docling", "after")
READY_TIMEOUT = 900.0
CHUNKS_PER_BATCH = 32
RERANK_PASSAGES = 50


def _load_sibling(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


base = _load_sibling("measure_worker_ram")
MB = base.MB


# ══ funções puras (cobertas por tests/test_measure_embed_worker_ram.py) ═══════════════════════════
VOCABULARY = (
    "indexação trecho busca documento página tabela método resultado análise modelo vetor consulta projeto "
    "índice memória conversão motor arquivo registro amostra critério intervalo grupo variável medida erro "
    "index chunk search document page table method result analysis model vector query project memory engine "
    "file record sample criterion interval group variable measure error baseline outcome trial effect"
).split()


def synthetic_text(seed: int, chars: int) -> str:
    """Texto sintético determinístico de exatamente `chars` caracteres (nada factual, sem dado de usuário)."""
    if chars < 1:
        raise ValueError("chars deve ser >= 1")
    words: list[str] = []
    state = seed * 2654435761 % (1 << 32) or 1
    size = 0
    while size < chars:
        state = (state * 1103515245 + 12345) % (1 << 31)
        word = VOCABULARY[state % len(VOCABULARY)]
        words.append(word)
        size += len(word) + 1
    return " ".join(words)[:chars]


def make_index_batches(count: int, chunk_chars: int, run_id: int, nonce: str, model) -> list[dict]:
    """`count` mensagens `index_batch` válidas (validadas pelo próprio contrato), 32 trechos cada."""
    from artigo2md.embedding import contract

    batches = []
    for index in range(count):
        chunks = [contract.Chunk(ordinal, synthetic_text(index * 1000 + ordinal, chunk_chars))
                  for ordinal in range(CHUNKS_PER_BATCH)]
        batches.append(contract.build_index_batch(run_id, nonce, index, count, model, chunks))
    return batches


def make_rerank_passages(chunk_chars: int, seed: int = 7) -> list[dict]:
    return [{"id": i, "text": synthetic_text(seed * 100 + i, chunk_chars)} for i in range(RERANK_PASSAGES)]


def check_broker_port(port: int) -> None:
    """A ferramenta nunca mede contra o RabbitMQ real do operador."""
    if port == REAL_BROKER_PORT:
        raise SystemExit("Recusado: a porta 5672 é a do RabbitMQ real. Use o arquivo de ambiente da stack ISOLADA.")


def phase_of(raw_run: dict, t: float) -> str | None:
    for phase in raw_run["phases"]:
        end = phase["end_t"] if phase.get("end_t") is not None else math.inf
        if phase["start_t"] <= t <= end:
            return phase["name"]
    return None


def docling_total(sample: dict, metric: str) -> float:
    return sum(p[metric] for p in sample["procs"] if p["role"] == "docling" and p.get(metric) is not None)


def summarize_run(raw_run: dict) -> dict:
    """Pico do filho e do principal por fase, pico do Docling e menor `available`, tudo das amostras do run."""
    metric = base.run_metric_name(raw_run)
    phases: dict[str, dict] = {}
    for name in PHASES:
        samples = [s for s in raw_run["samples"] if phase_of(raw_run, s["t"]) == name]
        child = [p[metric] for s in samples for p in s["procs"] if p["role"] == "child" and p.get(metric) is not None]
        main = [p[metric] for s in samples for p in s["procs"] if p["role"] == "main" and p.get(metric) is not None]
        docs = [docling_total(s, metric) for s in samples]
        phases[name] = {
            "samples": len(samples),
            "child_peak_mb": max(child, default=None),
            "child_last_mb": child[-1] if child else None,
            "main_peak_mb": max(main, default=None),
            "docling_peak_total_mb": max(docs, default=None) if any(docs) else None,
            "min_available_mb": min((s["available_mb"] for s in samples), default=None),
        }
    children = base.children_by_pid(raw_run, metric)
    child_values = [p[metric] for samples in children.values() for p in samples]
    batch_seconds = [e["seconds"] for e in raw_run.get("events", []) if e.get("type") == "batch_embedded"]
    rpc = raw_run.get("rpc", [])
    return {
        "metric": metric,
        "phases": phases,
        "child_pids": sorted(children),
        "child_peak_mb": max(child_values, default=None),
        "child_idle_mb": phases["idle"]["child_last_mb"],
        "main_peak_mb": max((p["main_peak_mb"] for p in phases.values() if p["main_peak_mb"] is not None),
                            default=None),
        "docling_peak_total_mb": max((p["docling_peak_total_mb"] for p in phases.values()
                                      if p["docling_peak_total_mb"] is not None), default=None),
        "min_available_mb": min((s["available_mb"] for s in raw_run["samples"]), default=None),
        "batch_seconds": batch_seconds,
        "rpc": {kind: [r["seconds"] for r in rpc if r["kind"] == kind and r.get("seconds") is not None]
                for kind in ("embed_query", "rerank")},
    }


def derive_min_free_memory(raw: dict) -> dict:
    """`min_free_memory = ceil(pico_do_filho × margem)` (research.md, Decision 8; mesma regra da conversão).

    `pico` = maior pico do filho do worker em todas as repetições e fases (inclusive junto do Docling); `margem` =
    dispersão observada entre repetições (maior pico ÷ menor pico por repetição), arredondada para cima em passos de
    0,05 e nunca abaixo de 1. Com uma só repetição não há dispersão e a margem fica em 1,00 (dito no relatório).
    """
    runs = [r for r in raw["runs"] if r["samples"] and not r.get("failure")]
    if not runs:
        raise ValueError("nenhuma repetição completa na saída bruta")
    summaries = [summarize_run(r) for r in runs]
    if len({s["metric"] for s in summaries}) != 1:
        raise ValueError("as repetições usam métricas de memória diferentes")
    peaks = [s["child_peak_mb"] for s in summaries]
    peak, lowest = max(peaks), min(peaks)
    margin = max(1.0, math.ceil(round(peak / lowest / MARGIN_STEP, 9)) * MARGIN_STEP)
    margin = round(margin, 2)
    return {
        "metric": summaries[0]["metric"], "runs": len(runs), "run_peaks_mb": peaks, "peak_mb": peak,
        "lowest_peak_mb": lowest, "margin": margin,
        "min_free_memory_mb": base.derive_min_free_memory(peak, margin),
        "total_mb": raw["system"]["total_mb"],
        "min_available_with_docling_mb": min(
            (s["phases"]["with_docling"]["min_available_mb"] for s in summaries
             if s["phases"]["with_docling"]["min_available_mb"] is not None), default=None),
        "docling_peak_total_mb": max((s["docling_peak_total_mb"] for s in summaries
                                      if s["docling_peak_total_mb"] is not None), default=None),
    }


def merge_raw(raws: list[dict]) -> dict:
    merged = json.loads(json.dumps(raws[0]))
    for other in raws[1:]:
        if other["system"]["hw_model"] != merged["system"]["hw_model"] or other["batch"] != merged["batch"]:
            raise ValueError("as saídas brutas são de máquinas ou lotes diferentes")
        merged["runs"].extend(other["runs"])
    return merged


def percentile(values: list[float], fraction: float) -> float:
    """Percentil por posição mais próxima (sem interpolação): `ceil(n × fração)`-ésimo menor valor."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


# ══ medição (impuro: processos, broker, sistema) ══════════════════════════════════════════════════
def take_sample(worker_pid: int, docling_pid: int | None, t0: float) -> dict:
    import psutil

    main = psutil.Process(worker_pid)
    procs = [base.read_process(main, "main")]
    try:
        for child in main.children(recursive=True):
            try:
                role = base.classify_child(child.cmdline())
            except psutil.Error:
                role = "child"
            procs.append(base.read_process(child, role))
    except psutil.Error:
        pass
    if docling_pid is not None:
        try:
            top = psutil.Process(docling_pid)
            procs.append(base.read_process(top, "docling"))
            for child in top.children(recursive=True):
                procs.append(base.read_process(child, "docling"))
        except psutil.Error:
            pass
    vm = psutil.virtual_memory()
    return {"t": round(time.monotonic() - t0, 3), "available_mb": vm.available / MB, "total_mb": vm.total / MB,
            "procs": [p for p in procs if p]}


class Bus:
    """Publica lotes e RPC e lê eventos do RabbitMQ ISOLADO, sempre na topologia de teste do token."""

    def __init__(self, token: str):
        import pika

        from artigo2md.embedding import contract, topology
        from artigo2md.jobqueue import settings as queue_settings

        credentials = queue_settings.resolve_credentials()
        self.port = queue_settings.resolve_port()
        check_broker_port(self.port)
        self.pika, self.contract, self.rk_embed = pika, contract, topology.RK_EMBED
        self.topology = topology.scoped_test_topology(token)
        self.conn = pika.BlockingConnection(pika.ConnectionParameters(
            host="127.0.0.1", port=self.port, virtual_host="/", heartbeat=60, connection_attempts=1,
            credentials=pika.PlainCredentials(credentials.user, credentials.password)))
        self.channel = self.conn.channel()
        self.channel.confirm_delivery()
        topology.declare(self.channel, self.topology)
        self.replies: dict[str, float] = {}
        self.reply_bodies: dict[str, str] = {}
        self.channel.basic_consume("amq.rabbitmq.reply-to", self._on_reply, auto_ack=True)

    def _on_reply(self, _ch, _method, properties, body) -> None:
        self.replies[properties.correlation_id] = time.monotonic()
        self.reply_bodies[properties.correlation_id] = json.loads(body).get("type", "")

    def consumers(self) -> int:
        return self.channel.queue_declare(self.topology.queue_embed, passive=True).method.consumer_count

    def publish_batch(self, message: dict) -> None:
        body = self.contract.encode(message, max_bytes=self.contract.MAX_INDEX_BATCH_BYTES)
        props = self.pika.BasicProperties(content_type="application/json", delivery_mode=2)
        self.channel.basic_publish(self.topology.exchange_index, self.rk_embed, body, props, mandatory=True)

    def publish_rpc(self, queue: str, message: dict) -> str:
        correlation = secrets.token_hex(8)
        body = self.contract.encode(message, max_bytes=self.contract.MAX_RPC_REQUEST_BYTES)
        props = self.pika.BasicProperties(content_type="application/json", correlation_id=correlation,
                                          reply_to="amq.rabbitmq.reply-to", delivery_mode=1)
        self.channel.basic_publish("", queue, body, props, mandatory=True)
        return correlation

    def pump(self) -> None:
        self.conn.process_data_events(time_limit=0)

    def drain_events(self) -> list[dict]:
        out = []
        while True:
            method, _props, body = self.channel.basic_get(self.topology.queue_events, auto_ack=True)
            if method is None:
                return out
            out.append(json.loads(body))

    def cleanup(self) -> None:
        """Remove as filas e exchanges do escopo de teste (só nomes `artigo2md.test.<token>.*`)."""
        t = self.topology
        try:
            for queue in (t.queue_embed, t.queue_retry, t.queue_dead, t.queue_events, t.queue_rpc_embed_query,
                          t.queue_rpc_rerank):
                assert queue.startswith("artigo2md.test.")
                self.channel.queue_delete(queue)
            for exchange in (t.exchange_index, t.exchange_retry, t.exchange_dead, t.exchange_events):
                assert exchange.startswith("artigo2md.test.")
                self.channel.exchange_delete(exchange)
        except Exception:  # noqa: BLE001 - limpeza de melhor esforço; o broker isolado é removido ao fim
            pass

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001
            pass


def worker_environment() -> dict[str, str]:
    """Ambiente do worker: o do operador desta sessão sem credenciais avulsas; a stack isolada vem de
    `ARTIGO2MD_STACK_ENV`; Hugging Face em modo offline (nenhum acesso externo)."""
    env = {k: v for k, v in os.environ.items() if k not in ("RABBITMQ_DEFAULT_USER", "RABBITMQ_DEFAULT_PASS",
                                                          "ARTIGO2MD_RABBITMQ_PORT")}
    if not env.get("ARTIGO2MD_STACK_ENV"):
        raise SystemExit("Defina ARTIGO2MD_STACK_ENV com o arquivo de ambiente da stack ISOLADA.")
    env["HF_HUB_OFFLINE"] = "1"
    return env


def run_once(label: str, pdfs: list[Path], args: argparse.Namespace, work: Path) -> dict:
    token = "ram" + secrets.token_hex(4)
    bus = Bus(token)
    log_path = work / f"embed-{label}.log"
    cmd = [sys.executable, "-m", "artigo2md.cli", "embed-worker", "--test-scope", token,
           "--min-free-memory", "0"]
    env = worker_environment()
    t0 = time.monotonic()
    with open(log_path, "wb") as log:
        worker = subprocess.Popen(cmd, env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                                  start_new_session=True)
    raw: dict = {"label": label, "args": cmd[3:], "broker_port": bus.port, "started_at": datetime.now(timezone.utc)
                 .isoformat(), "samples": [], "events": [], "rpc": [], "phases": [], "failure": None,
                 "worker_exit_code": None, "docling": None, "load": {
                     "batches_per_round": args.load_batches, "chunks_per_batch": CHUNKS_PER_BATCH,
                     "chunk_chars": args.chunk_chars, "rpc_every_s": args.rpc_every,
                     "rerank_passages": RERANK_PASSAGES}}
    state = {"docling": None, "pending_batches": 0, "pending_rpc": {}, "round": 0}
    model = None

    def start_phase(name: str) -> None:
        if raw["phases"]:
            raw["phases"][-1]["end_t"] = round(time.monotonic() - t0, 3)
        raw["phases"].append({"name": name, "start_t": round(time.monotonic() - t0, 3), "end_t": None})

    def tick() -> None:
        docling_pid = state["docling"].pid if state["docling"] and state["docling"].poll() is None else None
        raw["samples"].append(take_sample(worker.pid, docling_pid, t0))
        bus.pump()
        for event in bus.drain_events():
            record = {"t": round(time.monotonic() - t0, 3), "type": event["type"], "batch_index": event.get("batch_index"),
                      "seconds": event.get("seconds"), "code": event.get("code")}
            raw["events"].append(record)
            state["pending_batches"] -= 1
        now = time.monotonic()
        for corr, (kind, sent) in list(state["pending_rpc"].items()):
            if corr in bus.replies:
                raw["rpc"].append({"kind": kind, "seconds": round(bus.replies.pop(corr) - sent, 4),
                                   "reply_type": bus.reply_bodies.pop(corr, ""), "sent_t": round(sent - t0, 3),
                                   "batches_pending": state.get("pending_at_send", {}).get(corr)})
                del state["pending_rpc"][corr]
            elif now - sent > 120:
                raw["rpc"].append({"kind": kind, "seconds": None, "reply_type": "timeout",
                                   "sent_t": round(sent - t0, 3)})
                del state["pending_rpc"][corr]

    def wait(predicate, what: str, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if worker.poll() is not None:
                raw["failure"] = f"o worker terminou antes de {what} (código {worker.returncode})"
                return False
            started = time.monotonic()
            tick()
            if predicate():
                return True
            time.sleep(max(0.0, SAMPLE_INTERVAL - (time.monotonic() - started)))
        raw["failure"] = f"tempo esgotado esperando {what}"
        return False

    next_rpc = {"at": 0.0, "n": 0}

    def maybe_rpc() -> None:
        if time.monotonic() < next_rpc["at"] or state["pending_rpc"]:
            return
        kind = ("embed_query", "rerank")[next_rpc["n"] % 2]
        query = synthetic_text(900 + next_rpc["n"], 120)
        if kind == "embed_query":
            message = bus.contract.build_embed_query(model, query)
            queue = bus.topology.queue_rpc_embed_query
        else:
            message = bus.contract.build_rerank(contract_reranker, query, passages)
            queue = bus.topology.queue_rpc_rerank
        corr = bus.publish_rpc(queue, message)
        state["pending_rpc"][corr] = (kind, time.monotonic())
        state.setdefault("pending_at_send", {})[corr] = state["pending_batches"]
        next_rpc["n"] += 1
        next_rpc["at"] = time.monotonic() + args.rpc_every

    def publish_round() -> None:
        state["round"] += 1
        for message in make_index_batches(args.load_batches, args.chunk_chars, state["round"], nonce, model):
            bus.publish_batch(message)
            state["pending_batches"] += 1

    try:
        from artigo2md.embedding.model_registry import EMBEDDING_MODEL, RERANKER_MODEL
        from artigo2md.embedding.model_process import EMBEDDING_DIMENSION
        from artigo2md.embedding import contract

        model = contract.ModelRef(EMBEDDING_MODEL.repo_id, EMBEDDING_MODEL.revision, EMBEDDING_DIMENSION)
        contract_reranker = contract.ModelRef(RERANKER_MODEL.repo_id, RERANKER_MODEL.revision)
        passages = make_rerank_passages(args.chunk_chars)
        nonce = secrets.token_urlsafe(24)
        start_phase("startup")
        if not wait(lambda: bus.consumers() >= 1, "o consumidor da fila de lotes", READY_TIMEOUT):
            return raw
        raw["ready_t"] = round(time.monotonic() - t0, 3)
        start_phase("idle")
        end = time.monotonic() + args.idle_seconds
        wait(lambda: time.monotonic() >= end, "o fim da ociosidade", args.idle_seconds + 60)
        if raw["failure"]:
            return raw
        start_phase("load")
        raw["warmup_done_t"] = raw["phases"][-1]["start_t"]
        publish_round()

        def load_done() -> bool:
            maybe_rpc()
            return state["pending_batches"] <= 0 and not state["pending_rpc"]

        if not wait(load_done, "o fim da carga", args.phase_timeout):
            return raw
        if pdfs:
            start_phase("with_docling")
            outdir = work / f"convert-{label}"
            convert = [sys.executable, "-m", "artigo2md.cli", "convert", *map(str, pdfs), "-o", str(outdir),
                       "-e", "docling"]
            started_at = time.monotonic()
            state["docling"] = subprocess.Popen(convert, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                stdin=subprocess.DEVNULL, start_new_session=True)

            def docling_phase_done() -> bool:
                maybe_rpc()
                alive = state["docling"].poll() is None
                if alive and state["pending_batches"] <= 0:
                    publish_round()
                return not alive and state["pending_batches"] <= 0 and not state["pending_rpc"]

            ok = wait(docling_phase_done, "o fim da conversão junto da carga", args.phase_timeout)
            raw["docling"] = {"command": "artigo2md convert -e docling <3 PDFs do lote>",
                              "exit_code": state["docling"].poll(),
                              "wall_seconds": round(time.monotonic() - started_at, 2),
                              "markdown_files": len(list(outdir.rglob("*.md"))) if outdir.exists() else 0}
            if not ok:
                return raw
        start_phase("after")
        for _ in range(4):
            tick()
            time.sleep(SAMPLE_INTERVAL)
    finally:
        docling = state["docling"]
        if docling is not None and docling.poll() is None:
            os.killpg(docling.pid, signal.SIGTERM)
            try:
                docling.wait(30)
            except subprocess.TimeoutExpired:
                os.killpg(docling.pid, signal.SIGKILL)
        if raw["phases"]:
            raw["phases"][-1]["end_t"] = round(time.monotonic() - t0, 3)
        if worker.poll() is None:
            worker.send_signal(signal.SIGTERM)
            try:
                worker.wait(60)
            except subprocess.TimeoutExpired:
                os.killpg(worker.pid, signal.SIGKILL)
                worker.wait(30)
        raw["worker_exit_code"] = worker.returncode
        raw["events_summary"] = {
            "batch_embedded": sum(1 for e in raw["events"] if e["type"] == "batch_embedded"),
            "batch_failed": sum(1 for e in raw["events"] if e["type"] == "batch_failed"),
            "rpc_ok": sum(1 for r in raw["rpc"] if r.get("seconds") is not None),
            "rpc_timeout": sum(1 for r in raw["rpc"] if r.get("seconds") is None)}
        raw["worker_log_lines"] = len(log_path.read_text(encoding="utf-8", errors="replace").splitlines())
        bus.cleanup()
        bus.close()
    return raw


def command_run(args: argparse.Namespace) -> int:
    batch_dir = Path(args.batch_dir).resolve()
    manifest = json.loads((batch_dir / "manifesto.json").read_text(encoding="utf-8"))
    pdfs = [batch_dir / item["name"] for item in manifest]
    for item, path in zip(manifest, pdfs):
        if base.sha256_of(path) != item["sha256"]:
            print(f"O SHA-256 de {path.name} difere do manifesto; gere o lote de novo.", file=sys.stderr)
            return 2
    if args.no_docling:
        pdfs = []
    work = Path(tempfile.mkdtemp(prefix="artigo2md-embed-ram-"))
    result = {"schema": SCHEMA, "system": base.system_info(), "batch": manifest, "runs": []}
    try:
        for index in range(1, args.runs + 1):
            print(f"== repetição {index}/{args.runs} ==", flush=True)
            run = run_once(f"run{index}", pdfs, args, work)
            result["runs"].append(run)
            if run["failure"]:
                print(f"   FALHA: {run['failure']}", file=sys.stderr)
    finally:
        import shutil

        shutil.rmtree(work, ignore_errors=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Saída bruta gravada em {args.out}")
    return 1 if any(r["failure"] for r in result["runs"]) else 0


# ══ relatório (gerado da saída bruta) ═════════════════════════════════════════════════════════════
def _fmt(value: float | None, digits: int = 0) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def _stats(values: list[float]) -> str:
    if not values:
        return "—"
    return (f"n={len(values)}; mín {min(values):.2f}; mediana {statistics.median(values):.2f}; "
            f"p95 {percentile(values, 0.95):.2f}; máx {max(values):.2f}")


def render_report(raw: dict) -> str:
    system, lines = raw["system"], []
    out = lines.append
    first = raw["runs"][0]
    out("# Medição de RAM do worker de embeddings (FR-043)")
    out("")
    out("Gerado por `tools/measure_embed_worker_ram.py report` a partir da saída bruta da execução "
        "(`embed-worker-ram-measurement.raw.json`); cada número abaixo vem dessa saída, sem valor digitado à mão ou "
        "estimado. Unidades: MB = 1 MiB (1048576 bytes).")
    out("")
    out("## Máquina")
    out("")
    out(f"- Modelo (`sysctl -n hw.model`): `{system['hw_model']}`")
    out(f"- Memória total (`sysctl -n hw.memsize`): {system['hw_memsize_bytes']} bytes "
        f"({int(system['hw_memsize_bytes']) / (1 << 30):.0f} GiB); `psutil.virtual_memory().total` = "
        f"{system['total_mb']:.0f} MB")
    out(f"- Sistema (`sw_vers`): {' | '.join(part.strip() for part in system['sw_vers'].splitlines())}")
    out(f"- Python {system['python']}, psutil {system['psutil']}, {system['platform']}")
    out("")
    out("## O que foi medido")
    out("")
    load = first["load"]
    out(f"- Comando do worker: `artigo2md {' '.join(first['args'])}` (broker isolado em 127.0.0.1:{first['broker_port']}; "
        "filas `artigo2md.test.<token>.*`); HF_HUB_OFFLINE=1.")
    out(f"- Carga: {load['batches_per_round']} lotes `index_batch` de {load['chunks_per_batch']} trechos de "
        f"{load['chunk_chars']} caracteres por rodada (texto sintético determinístico) e um pedido RPC a cada "
        f"{load['rpc_every_s']} s, alternando `embed_query` e `rerank` ({load['rerank_passages']} passagens).")
    docs = first.get("docling")
    out("- Junto do Docling: " + (f"`{docs['command']}` sobre os PDFs abaixo." if docs else "não executado."))
    out("")
    out("| Nome | Páginas | Perfil | Bytes | SHA-256 |")
    out("|------|--------:|--------|------:|---------|")
    for item in raw["batch"]:
        out(f"| `{item['name']}` | {item['pages']} | {item['profile']} | {item['bytes']} | `{item['sha256']}` |")
    out("")
    out("PDFs sintéticos gerados por `tools/measure_worker_ram.py make-batch`; nenhum PDF de usuário.")
    out("")
    runs = [r for r in raw["runs"] if r["samples"]]
    summaries = {r["label"]: summarize_run(r) for r in runs}
    metric = next(iter(summaries.values()))["metric"]
    out(f"Métrica de memória: `{metric}`"
        + (" (USS indisponível sem privilégio de administrador no macOS: `psutil` devolve `AccessDenied`; usada a "
           "pegada física do `footprint`)" if metric == "footprint_mb" else "") + ".")
    out("")
    out("## Repetições")
    out("")
    out("| Repetição | PID do filho | Pronto após (s) | Ocioso: filho (MB) | Pico do filho (MB) | Pico do principal (MB) "
        "| Pico do Docling, soma (MB) | Menor `available` (MB) | Lotes ok/falha | RPC ok/sem resposta | Saída do worker |")
    out("|----|----|-------:|-------:|-------:|-------:|-------:|-------:|-----:|-----:|-----:|")
    for run in runs:
        s, ev = summaries[run["label"]], run.get("events_summary", {})
        out(f"| {run['label']} | {', '.join(map(str, s['child_pids']))} | {_fmt(run.get('ready_t'), 1)} | "
            f"{_fmt(s['child_idle_mb'])} | {_fmt(s['child_peak_mb'])} | {_fmt(s['main_peak_mb'])} | "
            f"{_fmt(s['docling_peak_total_mb'])} | {_fmt(s['min_available_mb'])} | "
            f"{ev.get('batch_embedded', 0)}/{ev.get('batch_failed', 0)} | {ev.get('rpc_ok', 0)}/{ev.get('rpc_timeout', 0)} "
            f"| {run['worker_exit_code']} |")
    out("")
    out("## Por fase (pico do filho do worker, MB)")
    out("")
    out("| Repetição | " + " | ".join(PHASES) + " |")
    out("|----|" + "|".join("-------:" for _ in PHASES) + "|")
    for run in runs:
        phases = summaries[run["label"]]["phases"]
        out(f"| {run['label']} | " + " | ".join(_fmt(phases[n]["child_peak_mb"]) for n in PHASES) + " |")
    out("")
    out("## Memória disponível junto do Docling")
    out("")
    out("| Repetição | Conversão: código de saída | Duração (s) | Arquivos `.md` | Menor `available` na fase (MB) |")
    out("|----|-------:|-------:|-------:|-------:|")
    for run in runs:
        d = run.get("docling") or {}
        phase = summaries[run["label"]]["phases"]["with_docling"]
        out(f"| {run['label']} | {d.get('exit_code', '—')} | {_fmt(d.get('wall_seconds'), 1)} | "
            f"{d.get('markdown_files', '—')} | {_fmt(phase['min_available_mb'])} |")
    out("")
    all_batch = [x for s in summaries.values() for x in s["batch_seconds"]]
    out("## Tempos observados no worker (de apoio às tarefas 12.2.3 e 12.2.4)")
    out("")
    out(f"- Segundos de inferência de um lote de {CHUNKS_PER_BATCH} trechos (campo `seconds` do `batch_embedded`): "
        f"{_stats(all_batch)}.")
    ok = sum(r.get("events_summary", {}).get("rpc_ok", 0) for r in runs)
    lost = sum(r.get("events_summary", {}).get("rpc_timeout", 0) for r in runs)
    out(f"- Pedidos RPC (`embed_query` e `rerank`) durante a carga: {ok} respondidos e {lost} sem resposta. O tempo de "
        "cada RPC NÃO é reportado aqui: este cliente só consulta o broker a cada 0,5 s (a mesma cadência da amostragem de "
        "memória), então o tempo visto no bruto tem granularidade de 0,5 s. A espera de uma consulta atrás de lotes é medida "
        "com sondagem apertada pela tarefa 12.2.3 (`rpc-wait-measurement.md`).")
    out("")
    out(render_derivation(raw))
    return "\n".join(lines) + "\n"


def render_derivation(raw: dict) -> str:
    d = derive_min_free_memory(raw)
    lines = [
        "## Derivação do padrão de `--min-free-memory` do `embed-worker`",
        "",
        "Regra (`research.md`, Decision 8; a mesma da conversão, com as constantes extraídas só dos números acima; "
        "`tools/measure_embed_worker_ram.py derive` reproduz esta seção a partir da saída bruta):",
        "",
        f"- Métrica de memória: `{d['metric']}`. Pico do filho (maior valor em todas as repetições e fases, inclusive "
        f"junto do Docling) = **{d['peak_mb']:.0f} MB**; picos por repetição: "
        f"{', '.join(f'{p:.0f}' for p in d['run_peaks_mb'])} MB.",
        f"- `margem` = dispersão entre repetições (maior pico ÷ menor pico = {d['peak_mb'] / d['lowest_peak_mb']:.3f}), "
        f"arredondada para cima em passos de {MARGIN_STEP} = **{d['margin']:.2f}**"
        + (" (com uma só repetição não há dispersão a observar)." if d["runs"] == 1 else "."),
        f"- `min_free_memory` = ⌈{d['peak_mb']:.0f} × {d['margin']:.2f}⌉ = **{d['min_free_memory_mb']} MB**.",
        f"- Contexto: memória total {d['total_mb']:.0f} MB; maior consumo somado do Docling na mesma amostra = "
        f"{_fmt(d['docling_peak_total_mb'])} MB; menor `available` observada junto do Docling = "
        f"{_fmt(d['min_available_with_docling_mb'])} MB.",
        "",
        "Limites da medição (nada além disto foi medido): carga sintética (texto sem sentido, trechos de tamanho "
        "máximo), uma máquina, filho em MPS conforme o dispositivo informado pelo worker; o portão de memória só é "
        "consultado quando o filho precisa ser (re)carregado (`EmbedService._acquire_memory`), então o valor é a "
        "memória livre necessária para carregar os dois modelos de novo. `DEFAULT_WORKERS` e "
        "`DEFAULT_MIN_FREE_MEMORY_MB` do `jobqueue` não são afetados.",
        "",
        "```json",
        json.dumps({k: d[k] for k in ("metric", "runs", "run_peaks_mb", "peak_mb", "lowest_peak_mb", "margin",
                                      "min_free_memory_mb")}, ensure_ascii=False, indent=2),
        "```",
        "",
    ]
    return "\n".join(lines)


def _read_raws(paths: list[str]) -> dict:
    return merge_raw([json.loads(Path(path).read_text(encoding="utf-8")) for path in paths])


def command_report(args: argparse.Namespace) -> int:
    text = render_report(_read_raws(args.raw))
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Relatório gravado em {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def command_derive(args: argparse.Namespace) -> int:
    sys.stdout.write(render_derivation(_read_raws(args.raw)))
    return 0


def command_make_batch(args: argparse.Namespace) -> int:
    for item in base.make_batch(Path(args.dir)):
        print(f"{item['name']}: {item['pages']} páginas, {item['profile']}, sha256 {item['sha256']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    mk = sub.add_parser("make-batch", help="gera os PDFs sintéticos do lote de conversão e o manifesto")
    mk.add_argument("--dir", required=True)
    mk.set_defaults(func=command_make_batch)
    rn = sub.add_parser("run", help="mede o worker e grava a saída bruta (JSON)")
    rn.add_argument("--batch-dir", required=True)
    rn.add_argument("--out", required=True)
    rn.add_argument("--runs", type=int, default=3, help="repetições (worker novo em cada uma; padrão: 3)")
    rn.add_argument("--idle-seconds", type=float, default=20.0)
    rn.add_argument("--load-batches", type=int, default=12, help="lotes de 32 trechos por rodada (padrão: 12)")
    rn.add_argument("--chunk-chars", type=int, default=1800, help="caracteres por trecho (máximo do contrato: 2000)")
    rn.add_argument("--rpc-every", type=float, default=1.0, help="intervalo entre pedidos RPC, em s (padrão: 1)")
    rn.add_argument("--phase-timeout", type=float, default=1800.0)
    rn.add_argument("--no-docling", action="store_true", help="pula a fase junto do Docling")
    rn.set_defaults(func=command_run)
    rp = sub.add_parser("report", help="gera o relatório Markdown a partir da saída bruta")
    rp.add_argument("raw", nargs="+")
    rp.add_argument("--out")
    rp.set_defaults(func=command_report)
    dv = sub.add_parser("derive", help="aplica a regra de derivação aos números da saída bruta")
    dv.add_argument("raw", nargs="+")
    dv.set_defaults(func=command_derive)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
