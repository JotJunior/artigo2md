"""Relator de registros de acesso (chat-gateway, tarefas 6.6.1 a 6.6.4): fila limitada, lote, descarte contado, sem conteúdo."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

import httpx

from artigo2md.api.gateway.records import AccessPolicy, validate_report
from artigo2md.gateway.app import create_app
from artigo2md.gateway.config import EdgeConfig
from artigo2md.gateway.reporter import AccessReporter, route_model
from artigo2md.gateway.upstream import UpstreamClient

SECRET = "marcador-unico-pergunta-XYZ"
TOKEN = "a2m_gw_" + "S" * 43
KEY = "chave-interna-0123456789-ABCDEF"
CONFIG = EdgeConfig.from_env({"ARTIGO2MD_GATEWAY_ENGINE_KEY": KEY, "ARTIGO2MD_GATEWAY_API_URL": "http://api:8000"})
POLICY = AccessPolicy(unattributed_cap=10_000, coalesce_window=timedelta(seconds=60), max_batch=100)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Sink:
    """Sender falso: guarda os lotes e responde conforme `accept`."""

    def __init__(self, accept: bool = True) -> None:
        self.batches: list[list[dict]] = []
        self.accept = accept
        self.raises: Exception | None = None

    async def __call__(self, records: list[dict]) -> bool:
        self.batches.append(records)
        if self.raises is not None:
            raise self.raises
        return self.accept


def make(sink: Sink | None = None, **kwargs):
    sink = sink or Sink()
    clock = Clock()
    stamp = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)
    reporter = AccessReporter(sink, clock=clock, now=lambda: stamp, **kwargs)
    return reporter, sink, clock


def run(coro):
    return asyncio.run(coro)


def refuse(reporter: AccessReporter, n: int = 1, *, outcome="payload_too_large", status=413, path="/v1/conversations", origin="203.0.113.1"):
    for _ in range(n):
        assert reporter.report(method="POST", path=path, status=status, outcome=outcome, origin=origin)


# ── 6.6.2 só o que o gateway recusa sozinho, com rota-modelo e outcome da lista fechada ─────────────────────
def test_the_gateway_own_refusals_become_closed_list_records_that_the_api_accepts():
    reporter, sink, _ = make()
    scope = {"type": "http", "method": "POST", "path": "/v1/conversations/42/messages", "headers": [], "client": ("203.0.113.9", 1)}
    for code, status in [("payload_too_large", 413), ("unsupported_media_type", 415), ("origin_not_allowed", 403),
                         ("invalid_request", 400), ("not_found", 404)]:
        reporter.on_refusal(code, status, scope)
    reporter.report(method="GET", path="/inexistente/a/b", status=404, outcome="route_not_found", origin=None)
    reporter.report(method="TRACE", path="/v1/conversations", status=401, outcome="token_invalid", origin="2001:db8::1")
    assert run(reporter.flush()) == 7
    records = sink.batches[0]
    assert [r["outcome"] for r in records] == [
        "payload_too_large", "unsupported_media_type", "origin_not_allowed", "invalid_request", "route_not_found",
        "route_not_found", "token_invalid"]
    assert records[0]["route"] == "/v1/conversations/{conversation_id}/messages" and records[0]["origin"] == "203.0.113.9"
    assert records[5]["route"] == "unmatched" and records[5]["origin"] is None
    assert records[6]["method"] == "OTHER"
    assert all(set(r) == {"occurred_at", "method", "route", "status", "outcome", "origin", "occurrences"} for r in records)
    validated = validate_report({"records": records}, POLICY)  # o validador REAL da API aceita o corpo do relator
    assert len(validated) == 7


def test_health_and_codes_decided_by_the_api_are_never_reported():
    reporter, sink, _ = make()
    health = {"type": "http", "method": "GET", "path": "/health", "headers": [], "client": ("203.0.113.9", 1)}
    reporter.on_refusal("origin_not_allowed", 403, health)  # `GET /health` não gera registro, nem recusado por `Origin`
    reporter.on_refusal("gateway_rate_limited", 429, {**health, "path": "/v1/conversations"})  # do token: é da API
    reporter.on_refusal("gateway_cost_cap_reached", 403, {**health, "path": "/v1/conversations"})
    assert reporter.report(method="GET", path="/health", status=404, outcome="route_not_found", origin=None) is False
    assert reporter.pending() == 0 and run(reporter.flush()) == 0 and sink.batches == []


def test_an_outcome_status_pair_outside_the_closed_list_is_refused_without_raising():
    reporter, _, _ = make()
    assert reporter.report(method="GET", path="/v1/conversations", status=200, outcome="accepted", origin=None) is False
    assert reporter.report(method="GET", path="/v1/conversations", status=401, outcome="payload_too_large", origin=None) is False
    assert reporter.report(method="GET", path="/v1/conversations", status=401, outcome=None, origin=None) is False  # type: ignore[arg-type]
    assert reporter.pending() == 0


def test_the_route_is_always_a_model_never_the_raw_path():
    assert route_model("/v1/conversations") == "/v1/conversations"
    assert route_model("/v1/conversations/17") == "/v1/conversations/{conversation_id}"
    assert route_model("/v1/conversations/17/messages") == "/v1/conversations/{conversation_id}/messages"
    for path in ["/v1/conversations/abc", "/v1/conversations/1/messages/", "/v1/conversations/1/x", "/" + SECRET, "/v1/conversations?x=1"]:
        assert route_model(path) == "unmatched"


# ── nenhum token, cabeçalho, corpo ou texto no relato ───────────────────────────────────────────────────────
def test_nothing_but_the_closed_fields_reaches_the_report_or_the_log(caplog):
    caplog.set_level(logging.DEBUG, logger="artigo2md.gateway")
    reporter, sink, _ = make()
    scope = {
        "type": "http", "method": "POST", "path": f"/v1/conversations/{SECRET}/messages", "client": ("203.0.113.9", 1),
        "query_string": SECRET.encode(), "headers": [(b"authorization", f"Bearer {TOKEN}".encode()), (b"x-extra", SECRET.encode())],
    }
    reporter.on_refusal("payload_too_large", 413, scope)
    reporter.on_refusal("invalid_request", 400, {**scope, "path": "/v1/conversations/1"})
    run(reporter.flush())
    wire = json.dumps(sink.batches)
    assert SECRET not in wire and TOKEN not in wire and "Bearer" not in wire
    assert SECRET not in caplog.text and TOKEN not in caplog.text
    assert sink.batches[0][0]["route"] == "unmatched"


# ── 6.6.1 fila limitada, lote e descarte com contagem ───────────────────────────────────────────────────────
def test_a_full_queue_drops_the_oldest_and_counts_without_content(caplog):
    caplog.set_level("INFO", logger="artigo2md.gateway")
    reporter, sink, _ = make(queue_size=3, batch_size=10)
    for index in range(5):
        refuse(reporter, outcome="route_not_found", status=404, origin=f"203.0.113.{index}")
    assert reporter.pending() == 3 and reporter.dropped == 2
    run(reporter.flush())
    assert [r["origin"] for r in sink.batches[0]] == ["203.0.113.2", "203.0.113.3", "203.0.113.4"]  # ficaram os mais novos
    assert "2 relato(s)" in caplog.text and "203.0.113" not in caplog.text


def test_the_queue_never_grows_past_its_size_under_a_flood():
    reporter, _, _ = make(queue_size=50)
    for index in range(5000):
        refuse(reporter, outcome="route_not_found", status=404, origin=f"10.0.{index // 250}.{index % 250}")
    assert reporter.pending() == 50 and reporter.dropped == 4950


def test_a_batch_above_the_maximum_is_split_into_several_batches_in_order():
    reporter, sink, _ = make(batch_size=100)
    for index in range(250):
        refuse(reporter, outcome="route_not_found", status=404, origin=f"10.0.0.{index % 250}")
    assert run(reporter.flush()) == 250
    assert [len(b) for b in sink.batches] == [100, 100, 50] and reporter.pending() == 0
    assert all(len(b) <= 100 for b in sink.batches)
    validate_report({"records": sink.batches[0]}, POLICY)


# ── 6.6.3 falha do relato nunca derruba nem atrasa o pedido ─────────────────────────────────────────────────
def test_a_failed_batch_goes_back_to_the_front_and_nothing_is_retried_on_the_spot():
    sink = Sink(accept=False)
    reporter, _, _ = make(sink, batch_size=2)
    for index in range(5):
        refuse(reporter, outcome="route_not_found", status=404, origin=f"203.0.113.{index}")
    assert run(reporter.flush()) == 0
    assert len(sink.batches) == 1 and reporter.pending() == 5  # parou no primeiro lote que falhou
    sink.accept = True
    assert run(reporter.flush()) == 5
    assert [r["origin"] for batch in sink.batches[1:] for r in batch] == [f"203.0.113.{i}" for i in range(5)]  # mesma ordem


def test_a_sender_that_raises_is_logged_by_type_only_and_the_records_stay(caplog):
    caplog.set_level("INFO", logger="artigo2md.gateway")
    sink = Sink()
    sink.raises = RuntimeError(SECRET)
    reporter, _, _ = make(sink)
    refuse(reporter)
    assert run(reporter.flush()) == 0
    assert reporter.pending() == 1 and "RuntimeError" in caplog.text and SECRET not in caplog.text


def test_reporting_is_synchronous_without_io_and_never_raises_even_with_a_broken_clock():
    def broken() -> datetime:
        raise RuntimeError("relógio quebrado")

    reporter = AccessReporter(Sink(), now=broken)
    assert reporter.report(method="POST", path="/v1/conversations", status=413, outcome="payload_too_large", origin=None) is False
    reporter.on_refusal("payload_too_large", 413, {"type": "http", "method": "POST", "path": "/v1/conversations", "headers": []})


def test_a_slow_sender_does_not_delay_the_request_path():
    async def go():
        release = asyncio.Event()

        async def slow(records):
            await release.wait()
            return True

        reporter = AccessReporter(slow)
        refuse(reporter)
        flushing = asyncio.ensure_future(reporter.flush())
        await asyncio.sleep(0.01)  # envio travado
        started = asyncio.get_running_loop().time()
        refuse(reporter, 100)  # o pedido do cliente só enfileira: não espera o envio
        elapsed = asyncio.get_running_loop().time() - started
        assert await reporter.flush() == 0  # envio concorrente é ignorado, não empilha
        release.set()
        await flushing
        return elapsed, reporter.pending()

    elapsed, pending = run(go())
    assert elapsed < 0.1 and pending == 0  # o envio em andamento também levou o que chegou enquanto esperava


def test_the_api_down_end_to_end_keeps_the_batch_for_the_next_send():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("api fora do ar")
        body = json.loads(request.content)
        validate_report(body, POLICY)
        assert "x-gateway-token" not in request.headers and request.headers["authorization"] == f"Bearer {KEY}"
        return httpx.Response(204)

    async def go():
        client = UpstreamClient(CONFIG, transport=httpx.MockTransport(handler))
        reporter = AccessReporter(client.send_access_records)
        refuse(reporter, 3)
        first = await reporter.flush()
        second = await reporter.flush()
        await client.aclose()
        return first, second, reporter.pending()

    assert run(go()) == (0, 3, 0) and calls["n"] == 2


# ── agregação das recusas por limite de origem ──────────────────────────────────────────────────────────────
def test_origin_blocked_is_one_record_per_origin_and_window_with_occurrences():
    reporter, sink, clock = make(coalesce_seconds=60)
    refuse(reporter, 5, outcome="origin_blocked", status=429, origin="203.0.113.1")
    refuse(reporter, 2, outcome="origin_blocked", status=429, origin="203.0.113.2")
    assert reporter.pending() == 2
    clock.now += 61  # nova janela da mesma origem: novo registro
    refuse(reporter, 3, outcome="origin_blocked", status=429, origin="203.0.113.1")
    assert reporter.pending() == 3
    assert run(reporter.flush()) == 10
    assert [(r["origin"], r["occurrences"]) for r in sink.batches[0]] == [("203.0.113.1", 5), ("203.0.113.2", 2), ("203.0.113.1", 3)]
    validate_report({"records": sink.batches[0]}, POLICY)


def test_other_refusals_are_one_record_each_and_a_sent_aggregate_is_not_reopened():
    reporter, sink, _ = make()
    refuse(reporter, 3, outcome="payload_too_large", status=413)
    refuse(reporter, 1, outcome="origin_blocked", status=429)
    run(reporter.flush())
    refuse(reporter, 1, outcome="origin_blocked", status=429)  # o agregado anterior já foi enviado
    assert [len(b) for b in sink.batches] == [4] and reporter.pending() == 1
    assert all(r["occurrences"] == 1 for r in sink.batches[0])


def test_a_dropped_aggregate_counts_all_its_occurrences():
    reporter, _, _ = make(queue_size=1)
    refuse(reporter, 7, outcome="origin_blocked", status=429, origin="203.0.113.1")
    refuse(reporter, 1, outcome="payload_too_large")
    assert reporter.dropped == 7 and reporter.pending() == 1


# ── ciclo de vida ───────────────────────────────────────────────────────────────────────────────────────────
def test_the_background_task_flushes_periodically_and_close_sends_the_rest():
    async def go():
        sink = Sink()
        reporter = AccessReporter(sink, flush_seconds=0.05)
        refuse(reporter, 2)
        reporter.start()
        await asyncio.sleep(0.3)
        first = len(sink.batches)
        refuse(reporter, 1)
        await reporter.aclose()
        return first, sink.batches

    first, batches = run(go())
    assert first == 1 and len(batches) == 2 and len(batches[1]) == 1


def test_the_edge_guard_hook_feeds_the_reporter_through_the_app():
    from starlette.testclient import TestClient

    reporter, sink, _ = make()
    client = TestClient(create_app(CONFIG, on_refusal=reporter.on_refusal))
    assert client.get("/v1/conversations", headers={"Origin": "https://evil.test"}).status_code == 403
    assert client.post("/v1/conversations", content=b"x", headers={"Content-Type": "text/plain"}).status_code == 415
    assert client.post("/v1/conversations", content=b"x" * 70_000, headers={"Content-Type": "application/json"}).status_code == 413
    run(reporter.flush())
    assert [r["outcome"] for r in sink.batches[0]] == ["origin_not_allowed", "unsupported_media_type", "payload_too_large"]
    assert all(r["route"] == "/v1/conversations" for r in sink.batches[0])


def test_invalid_arguments_are_refused():
    import pytest

    for bad in [{"queue_size": 0}, {"batch_size": True}, {"flush_seconds": 0}, {"coalesce_seconds": float("inf")}]:
        with pytest.raises(ValueError):
            AccessReporter(Sink(), **bad)


def test_importing_the_reporter_pulls_no_api_store_llm_or_database_package():
    import subprocess
    import sys

    code = (
        "import sys, artigo2md.gateway.reporter;"
        "bad = [n for n in sys.modules if n.split('.')[0] in {'asyncpg','torch','sentence_transformers','transformers',"
        "'docling','pymupdf4llm','pika'} or n.startswith(('artigo2md.store','artigo2md.llm','artigo2md.api','artigo2md.embedding',"
        "'artigo2md.indexing','artigo2md.jobqueue'))];"
        "print(','.join(sorted(bad)))"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""
