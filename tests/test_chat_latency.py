"""Medição e teste de regressão de SC-006 (chat-engine, tarefas 8.2.1, 8.2.2, 10.1; spec SC-006, research Decision 19).

As metas de 500 ms até o primeiro pedaço e de 2 s para o cancelamento são requisito fechado pelo dono do produto
(decisão `dec-061`, checklists/api.md CHK012). O teste roda a API real (`create_app`, `FakeStore`) sob o uvicorn num
socket de loopback, com o provedor simulado de `tests/fake_llm.py` e um cliente `httpx` de verdade, e imprime os valores
medidos (`pytest -s`). Asserções: (a) de comportamento (o primeiro pedaço chega ANTES de o provedor emitir o seguinte,
isto é, o fluxo não é represado; a gravação `interrupted` acontece); (b) de regressão (tarefa 10.1): TODA amostra fica
dentro da meta, `GOAL_FIRST_CHUNK_SECONDS` e `GOAL_CANCEL_SECONDS`. Sem flakiness: os dois instantes vêm do mesmo
`time.perf_counter()` do processo de teste, o provedor é simulado (sem rede nem relógio externo) e a margem medida é de
mais de mil vezes (research Decision 19); o valor da meta nunca é afrouxado para o teste passar.

- 8.2.1: `t_cliente - t_provedor`: do instante em que o provedor entrega o primeiro `TextDelta` ao instante em que o
  quadro `text_delta` correspondente chega ao cliente.
- 8.2.2: do instante em que o cliente fecha a conexão ao instante em que a mensagem é gravada `interrupted`.
"""
from __future__ import annotations

import asyncio
import json
import socket
import statistics
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fake_llm import FakeProvider, Pause
from fake_store import FakeStore
from llm_support import KEY
from stack_isolation import assert_no_operator_ports

from artigo2md.api.app import create_app
from artigo2md.api.settings import ApiSettings
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.types import Final, MessageCost, TextDelta, TokenUsage

TOKEN = "tok-do-app-ABCDEF0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SAMPLES = 25
HOLD_SECONDS = 1.0  # o provedor segura o 2º pedaço por este tempo: o 1º tem de chegar antes
GOAL_FIRST_CHUNK_SECONDS = 0.5  # SC-006 (requisito fechado, dec-061): provedor entrega o 1º pedaço -> cliente o recebe
GOAL_CANCEL_SECONDS = 2.0  # SC-006 (requisito fechado, dec-061): desconexão -> gravação `interrupted`
CEILING_SECONDS = 5.0  # teto largo só para o teste não pendurar; NÃO é a meta de SC-006
SILENT_SAMPLES = 3
SILENT_CEILING_SECONDS = 30.0


class TimedProvider(FakeProvider):
    """`FakeProvider` que anota o instante (`perf_counter`) em que cada `TextDelta` sai do provedor.

    O cancelamento interrompe também uma pausa em curso (como um provedor real, que aborta o fluxo HTTP): o
    `FakeProvider` puro só confere o cancelamento entre dois itens do roteiro e esperaria o fim da pausa, o que mediria
    o dublê e não a API.
    """

    def __init__(self, scripts) -> None:
        super().__init__(scripts)
        self.delta_times: list[float] = []

    def stream(self, request, *, model):
        generation = super().stream(request, model=model)
        provider = self
        cancelled = asyncio.Event()

        class Timed:
            def __aiter__(self):
                return self._run()

            async def _run(self):
                iterator = generation.__aiter__()
                while True:
                    step = asyncio.ensure_future(iterator.__anext__())
                    stop = asyncio.ensure_future(cancelled.wait())
                    done, _ = await asyncio.wait({step, stop}, return_when=asyncio.FIRST_COMPLETED)
                    if step not in done:
                        step.cancel()
                        yield Final("cancelled", usage=TokenUsage(completeness="partial"), cost=MessageCost("unavailable"))
                        return
                    stop.cancel()
                    try:
                        event = step.result()
                    except StopAsyncIteration:
                        return
                    if isinstance(event, TextDelta):
                        provider.delta_times.append(time.perf_counter())
                    yield event

            async def cancel(self):
                cancelled.set()
                await generation.cancel()

        return Timed()

    async def aclose(self) -> None:
        return None


class TimedStore(FakeStore):
    """`FakeStore` que anota, por mensagem, o estado e o instante em que a gravação final termina."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.finished: dict[int, tuple[str, float]] = {}

    async def finish_assistant_message(self, message_id, **kwargs):
        result = await super().finish_assistant_message(message_id, **kwargs)
        self.finished[message_id] = (kwargs.get("status", ""), time.perf_counter())
        return result


def _free_port() -> int:
    while True:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port not in (5432, 5672, 8778, 15672):
            assert_no_operator_ports([port])
            return port


class Server:
    """A API sob o uvicorn num socket de loopback, numa thread."""

    def __init__(self, store) -> None:
        settings = ApiSettings.from_env({"ARTIGO2MD_API_APP_TOKEN": TOKEN}, Path("/nonexistent-cwd-for-tests"))
        self.app = create_app(settings, store=store)
        self.port = _free_port()
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> "Server":
        self.thread.start()
        deadline = time.monotonic() + 15
        while not self.server.started:
            assert time.monotonic() < deadline and self.thread.is_alive(), "o uvicorn não subiu"
            time.sleep(0.01)
        return self

    def __exit__(self, *exc) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=15)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def _summary(values: list[float]) -> str:
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]
    return (f"n={len(ordered)} mín={ordered[0] * 1000:.1f} ms mediana={statistics.median(ordered) * 1000:.1f} ms "
            f"p95={p95 * 1000:.1f} ms máx={ordered[-1] * 1000:.1f} ms")


@pytest.fixture(scope="module")
def server():
    store = TimedStore(index_scope="real")
    with Server(store) as srv:
        with httpx.Client(base_url=srv.base, headers=AUTH, timeout=30) as client:
            assert client.put("/v1/assistant/credential", json={"api_key": KEY}).status_code == 200
            assert client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}).status_code == 200
        srv.store = store
        yield srv


def _ask_stream(server: Server, provider: TimedProvider, client: httpx.Client):
    server.app.state.services.build_llm_provider = lambda _settings: provider
    cid = client.post("/v1/conversations", json={}).json()["id"]
    return cid, client.stream("POST", f"/v1/conversations/{cid}/messages", json={"content": "Pergunta de medição"})


def test_8_2_1_first_text_delta_reaches_the_client_before_the_provider_emits_the_next_one(server):
    latencies: list[float] = []
    with httpx.Client(base_url=server.base, headers=AUTH, timeout=30) as client:
        for _ in range(SAMPLES):
            provider = TimedProvider([[TextDelta("primeiro "), Pause(HOLD_SECONDS), TextDelta("segundo")]])
            _, stream = _ask_stream(server, provider, client)
            with stream as response:
                assert response.status_code == 200
                event = None
                arrived = None
                for line in response.iter_lines():
                    if line.startswith("event: "):
                        event = line[7:]
                    elif line.startswith("data: ") and event == "text_delta" and arrived is None:
                        arrived = time.perf_counter()
                        assert json.loads(line[6:])["text"] == "primeiro "
                        break
                assert arrived is not None and len(provider.delta_times) >= 1
                assert arrived < provider.delta_times[0] + HOLD_SECONDS, "o primeiro pedaço foi represado até o seguinte"
                latencies.append(arrived - provider.delta_times[0])
    assert len(latencies) == SAMPLES and max(latencies) < CEILING_SECONDS
    assert max(latencies) <= GOAL_FIRST_CHUNK_SECONDS, (
        f"SC-006: o primeiro pedaço levou {max(latencies) * 1000:.1f} ms; a meta é {GOAL_FIRST_CHUNK_SECONDS * 1000:.0f} ms")
    print(f"\n[SC-006 / 8.2.1] provedor -> quadro text_delta no cliente: {_summary(latencies)}")


def _disconnect_samples(server: Server, script, samples: int, ceiling: float) -> list[float]:
    """Tempo do fechamento da conexão pelo cliente até a gravação `interrupted`, `samples` vezes."""
    elapsed: list[float] = []
    with httpx.Client(base_url=server.base, headers=AUTH, timeout=60) as client:
        for _ in range(samples):
            provider = TimedProvider([script()])
            cid, stream = _ask_stream(server, provider, client)
            message_id = None
            with stream as response:
                event = None
                for line in response.iter_lines():
                    if line.startswith("event: "):
                        event = line[7:]
                    elif line.startswith("data: "):
                        if event == "message_started":
                            message_id = json.loads(line[6:])["message_id"]
                        elif event == "text_delta":
                            break
                closed_at = time.perf_counter()
                response.close()  # o cliente sai
            assert message_id is not None
            deadline = time.monotonic() + ceiling
            while server.store.finished.get(message_id, ("", 0.0))[0] != "interrupted":
                assert time.monotonic() < deadline, "a resposta não foi gravada como interrupted a tempo"
                time.sleep(0.001)
            elapsed.append(server.store.finished[message_id][1] - closed_at)
            messages = client.get(f"/v1/conversations/{cid}/messages").json()["messages"]
            assert messages[1]["status"] == "interrupted" and messages[1]["content"].startswith("parte 1 ")
    return elapsed


def _assert_cancel_goal(elapsed: list[float]) -> None:
    """SC-006: o cancelamento por desconexão encerra a geração em até `GOAL_CANCEL_SECONDS` em TODA amostra."""
    assert elapsed and max(elapsed) <= GOAL_CANCEL_SECONDS, (
        f"SC-006: o cancelamento levou {max(elapsed) * 1000:.1f} ms; a meta é {GOAL_CANCEL_SECONDS * 1000:.0f} ms")


def _streaming_script():
    """Modelo que segue emitindo texto (um pedaço a cada 50 ms) quando o cliente sai."""
    return [TextDelta("parte 1 "), *[x for _ in range(400) for x in (Pause(0.05), TextDelta("."))]]


def _silent_script():
    """Modelo em silêncio (rodada de ferramenta lenta, por exemplo) quando o cliente sai."""
    return [TextDelta("parte 1 "), Pause(60), TextDelta("nunca chega")]


def test_8_2_2_client_disconnect_while_the_model_is_streaming_is_stored_as_interrupted(server):
    elapsed = _disconnect_samples(server, _streaming_script, SAMPLES, CEILING_SECONDS)
    _assert_cancel_goal(elapsed)
    print(f"\n[SC-006 / 8.2.2] desconexão com o modelo emitindo texto -> gravação interrupted: {_summary(elapsed)}")


def test_8_2_2_client_disconnect_while_the_model_is_silent_is_stored_as_interrupted(server):
    elapsed = _disconnect_samples(server, _silent_script, SILENT_SAMPLES, SILENT_CEILING_SECONDS)
    _assert_cancel_goal(elapsed)
    print(f"\n[SC-006 / 8.2.2] desconexão com o modelo em silêncio -> gravação interrupted: {_summary(elapsed)}")
