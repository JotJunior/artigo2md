"""Ferramenta de medição de RAM do `embed-worker` (tarefa 12.1 de `document-index`): funções puras, sem Docker e sem
modelo, com amostras sintéticas. O script vive em `tools/` (fora do pacote instalado) e é carregado por caminho."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "measure_embed_worker_ram.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("measure_embed_worker_ram", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _proc(pid, role, rss, footprint):
    return {"pid": pid, "role": role, "rss_mb": rss, "uss_mb": None, "uss_error": "AccessDenied",
            "footprint_mb": footprint}


def _sample(t, available, procs):
    return {"t": t, "available_mb": available, "total_mb": 16000.0, "procs": procs}


def _run(label="run1", child_peak=2000.0, docling=True):
    main = lambda: _proc(1, "main", 60, 50)  # noqa: E731
    child = lambda fp: _proc(11, "child", 500, fp)  # noqa: E731
    dl = lambda fp: [_proc(21, "docling", 900, fp), _proc(22, "docling", 800, fp / 2)]  # noqa: E731
    samples = [
        _sample(0.5, 9000, [main(), child(100)]),                       # startup
        _sample(3.0, 8800, [main(), child(1500)]),                      # startup (modelo carregado)
        _sample(5.0, 8800, [main(), child(1400)]),                      # idle
        _sample(7.0, 8700, [main(), child(child_peak - 200)]),          # load
        _sample(9.0, 8600, [main(), child(child_peak - 100)]),          # load
        _sample(11.0, 6000, [main(), child(child_peak)] + dl(3000)),    # with_docling
        _sample(13.0, 5500, [main(), child(child_peak - 50)] + dl(4000)),
        _sample(16.0, 8000, [main(), child(1600)]),                     # after
    ]
    phases = [
        {"name": "startup", "start_t": 0.0, "end_t": 4.0},
        {"name": "idle", "start_t": 4.0, "end_t": 6.0},
        {"name": "load", "start_t": 6.0, "end_t": 10.0},
        {"name": "with_docling", "start_t": 10.0, "end_t": 15.0},
        {"name": "after", "start_t": 15.0, "end_t": 17.0},
    ]
    events = [{"t": 8.0, "type": "batch_embedded", "batch_index": 0, "seconds": 0.8, "code": None},
              {"t": 9.5, "type": "batch_embedded", "batch_index": 1, "seconds": 1.2, "code": None}]
    rpc = [{"kind": "embed_query", "seconds": 0.05, "reply_type": "embed_query_result"},
           {"kind": "rerank", "seconds": 0.9, "reply_type": "rerank_result"},
           {"kind": "rerank", "seconds": None, "reply_type": "timeout"}]
    return {"label": label, "samples": samples, "phases": phases, "events": events, "rpc": rpc, "failure": None,
            "worker_exit_code": 0, "ready_t": 3.0, "warmup_done_t": 6.0, "args": ["embed-worker"], "broker_port": 55442,
            "load": {"batches_per_round": 12, "chunks_per_batch": 32, "chunk_chars": 1800, "rpc_every_s": 1.0,
                     "rerank_passages": 50},
            "docling": {"command": "artigo2md convert -e docling <3 PDFs do lote>", "exit_code": 0, "wall_seconds": 4.0,
                        "markdown_files": 3} if docling else None,
            "events_summary": {"batch_embedded": 2, "batch_failed": 0, "rpc_ok": 2, "rpc_timeout": 1}}


def _raw(*runs):
    return {"schema": 1, "system": {"hw_model": "MacX", "hw_memsize_bytes": "17179869184", "sw_vers": "ProductName: macOS",
                                    "platform": "p", "python": "3.12", "psutil": "7", "total_mb": 16000.0},
            "batch": [{"name": "a.pdf", "pages": 1, "profile": "texto nativo", "bytes": 10, "sha256": "ab" * 32}],
            "runs": list(runs)}


# ── texto e mensagens sintéticos ───────────────────────────────────────────────────────────────
def test_synthetic_text_is_deterministic_and_has_the_exact_length(tool):
    assert tool.synthetic_text(3, 1800) == tool.synthetic_text(3, 1800)
    assert len(tool.synthetic_text(3, 1800)) == 1800
    assert tool.synthetic_text(3, 100) != tool.synthetic_text(4, 100)
    with pytest.raises(ValueError):
        tool.synthetic_text(1, 0)


def test_index_batches_are_valid_for_the_real_contract(tool):
    from artigo2md.embedding import contract

    model = contract.ModelRef("m", "r", 768)
    batches = tool.make_index_batches(3, 1800, 5, "n" * 24, model)
    assert len(batches) == 3
    for message in batches:
        parsed = contract.parse_index_batch(contract.encode(message, max_bytes=contract.MAX_INDEX_BATCH_BYTES))
        assert len(parsed.chunks) == 32 and parsed.batch_count == 3
    assert [b["batch_index"] for b in batches] == [0, 1, 2]


def test_rerank_passages_fit_the_contract(tool):
    from artigo2md.embedding import contract

    passages = tool.make_rerank_passages(1800)
    message = contract.build_rerank(contract.ModelRef("r", "v"), "consulta", passages)
    assert len(message["passages"]) == 50
    contract.encode(message, max_bytes=contract.MAX_RPC_REQUEST_BYTES)


# ── isolamento ─────────────────────────────────────────────────────────────────────────────────
def test_the_real_broker_port_is_refused(tool):
    with pytest.raises(SystemExit) as info:
        tool.check_broker_port(5672)
    assert "5672" in str(info.value)
    tool.check_broker_port(55442)


def test_worker_environment_requires_the_isolated_stack_env_and_drops_loose_credentials(tool, monkeypatch):
    monkeypatch.delenv("ARTIGO2MD_STACK_ENV", raising=False)
    with pytest.raises(SystemExit):
        tool.worker_environment()
    monkeypatch.setenv("ARTIGO2MD_STACK_ENV", "/x/stack.env")
    monkeypatch.setenv("RABBITMQ_DEFAULT_USER", "u")
    monkeypatch.setenv("RABBITMQ_DEFAULT_PASS", "p")
    monkeypatch.setenv("ARTIGO2MD_RABBITMQ_PORT", "5672")
    env = tool.worker_environment()
    assert env["ARTIGO2MD_STACK_ENV"] == "/x/stack.env" and env["HF_HUB_OFFLINE"] == "1"
    assert not {"RABBITMQ_DEFAULT_USER", "RABBITMQ_DEFAULT_PASS", "ARTIGO2MD_RABBITMQ_PORT"} & set(env)


# ── fases e resumo ─────────────────────────────────────────────────────────────────────────────
def test_phase_of_maps_times_to_phases(tool):
    run = _run()
    assert tool.phase_of(run, 1.0) == "startup"
    assert tool.phase_of(run, 5.0) == "idle"
    assert tool.phase_of(run, 12.0) == "with_docling"
    assert tool.phase_of(run, 99.0) is None


def test_summarize_run_peaks_per_phase_and_docling_total(tool):
    s = tool.summarize_run(_run(child_peak=2000.0))
    assert s["metric"] == "footprint_mb"
    assert s["child_peak_mb"] == 2000.0
    assert s["child_idle_mb"] == 1400
    assert s["phases"]["startup"]["child_peak_mb"] == 1500
    assert s["phases"]["load"]["child_peak_mb"] == 1900.0
    assert s["phases"]["with_docling"]["child_peak_mb"] == 2000.0
    assert s["docling_peak_total_mb"] == 6000.0  # 4000 + 2000 na mesma amostra
    assert s["phases"]["load"]["docling_peak_total_mb"] is None
    assert s["phases"]["with_docling"]["min_available_mb"] == 5500
    assert s["min_available_mb"] == 5500
    assert s["batch_seconds"] == [0.8, 1.2]
    assert s["rpc"] == {"embed_query": [0.05], "rerank": [0.9]}  # a resposta ausente não entra nos tempos
    assert s["main_peak_mb"] == 50


# ── derivação ──────────────────────────────────────────────────────────────────────────────────
def test_derivation_with_margin_from_dispersion_between_runs(tool):
    d = tool.derive_min_free_memory(_raw(_run("r1", 2000.0), _run("r2", 2100.0), _run("r3", 2300.0)))
    assert d["peak_mb"] == 2300.0 and d["lowest_peak_mb"] == 2000.0
    assert d["margin"] == 1.15  # 2300 / 2000 = 1,15 exatos
    assert d["min_free_memory_mb"] == 2645  # ceil(2300 * 1.15)
    assert d["runs"] == 3 and d["run_peaks_mb"] == [2000.0, 2100.0, 2300.0]
    assert d["docling_peak_total_mb"] == 6000.0


def test_derivation_single_run_has_margin_one(tool):
    d = tool.derive_min_free_memory(_raw(_run("r1", 2000.0)))
    assert d["margin"] == 1.0 and d["min_free_memory_mb"] == 2000


def test_derivation_ignores_failed_runs_and_refuses_without_complete_runs(tool):
    failed = _run("bad", 9999.0)
    failed["failure"] = "tempo esgotado"
    d = tool.derive_min_free_memory(_raw(_run("ok", 2000.0), failed))
    assert d["peak_mb"] == 2000.0
    with pytest.raises(ValueError):
        tool.derive_min_free_memory(_raw(failed))


def test_derivation_margin_rounds_up_in_steps(tool):
    d = tool.derive_min_free_memory(_raw(_run("a", 2000.0), _run("b", 2010.0)))
    assert d["margin"] == 1.05  # 1,005 sobe ao próximo passo de 0,05


# ── relatório e junção ─────────────────────────────────────────────────────────────────────────
def test_report_has_every_section_and_only_numbers_from_the_raw(tool):
    text = tool.render_report(_raw(_run("r1", 2000.0), _run("r2", 2300.0)))
    for heading in ("# Medição de RAM do worker de embeddings", "## Máquina", "## O que foi medido", "## Repetições",
                    "## Por fase", "## Memória disponível junto do Docling", "## Tempos observados",
                    "## Derivação do padrão de `--min-free-memory`"):
        assert heading in text
    assert "`MacX`" in text and "55442" in text
    assert "p95" in text and "n=4" in text  # 2 lotes por repetição, 2 repetições
    assert "2645" in text  # ceil(2300 × 1,15)
    assert "<ocioso>" not in text


def test_report_without_docling_phase_still_renders(tool):
    text = tool.render_report(_raw(_run("r1", 2000.0, docling=False)))
    assert "Junto do Docling: não executado." in text


def test_merge_requires_same_machine_and_batch(tool):
    a, b = _raw(_run("r1")), _raw(_run("r2"))
    assert [r["label"] for r in tool.merge_raw([a, b])["runs"]] == ["r1", "r2"]
    c = _raw(_run("r3"))
    c["system"]["hw_model"] = "Outra"
    with pytest.raises(ValueError):
        tool.merge_raw([a, c])


def test_percentile_nearest_rank(tool):
    assert tool.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.95) == 10
    assert tool.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.5) == 5
    assert tool.percentile([7.0], 0.95) == 7.0


def test_cli_report_and_derive_commands_from_a_raw_file(tool, tmp_path, capsys):
    raw_path = tmp_path / "raw.json"
    raw_path.write_text(json.dumps(_raw(_run("r1", 2000.0), _run("r2", 2100.0))), encoding="utf-8")
    out = tmp_path / "rel.md"
    assert tool.main(["report", str(raw_path), "--out", str(out)]) == 0
    assert "## Derivação" in out.read_text(encoding="utf-8")
    assert tool.main(["derive", str(raw_path)]) == 0
    assert '"min_free_memory_mb"' in capsys.readouterr().out
