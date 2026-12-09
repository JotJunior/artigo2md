"""Cadeia completa SEM rede e SEM Docker: cliente externo -> gateway (app real) -> API (app real) -> provedor falso.

O `UpstreamClient` do gateway fala com a API por um transporte que entrega cada pedido ao `TestClient` da API (a resposta SSE
já vem lida por inteiro, o que basta aos testes). O banco é o `FakeStore`, o assistente é o `FakeProvider` (`tests/fake_llm.py`)
e o guarda de rede dos testes continua valendo: nenhum soquete real é aberto. Usado por `test_gateway_readonly.py` (fase 8.2)
e `test_gateway_acceptance.py` (fase 8.3).
"""
from __future__ import annotations

import anyio.to_thread
import httpx
from fake_llm import FakeProvider
from starlette.testclient import TestClient
from test_api_gateway_engine_messages import ENGINE_KEY, issue, make_client
from test_chat_read_tools import World

from artigo2md.gateway.app import create_app
from artigo2md.gateway.config import EdgeConfig

__all__ = ["Chain", "ENGINE_KEY", "bearer"]


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


class ViaTestClient(httpx.AsyncBaseTransport):
    """Entrega o pedido do gateway ao app da API (em outra thread, porque o `TestClient` é síncrono)."""

    def __init__(self, api: TestClient) -> None:
        self.api = api
        self.seen: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        body = request.content

        def call() -> httpx.Response:
            reply = self.api.request(request.method, str(request.url).replace("http://api:8000", ""), content=body, headers=dict(request.headers))
            headers = {k: v for k, v in reply.headers.items() if k.lower() not in {"content-length", "content-encoding", "transfer-encoding"}}
            return httpx.Response(reply.status_code, headers=headers, content=reply.content)

        return await anyio.to_thread.run_sync(call)


class Chain:
    def __init__(self, provider: FakeProvider | None = None, world: World | None = None, **settings: str) -> None:
        self.world = world or World()
        self.provider = provider or FakeProvider([])
        self.api = make_client(self.world, self.provider, **settings)
        self.transport = ViaTestClient(self.api)
        config = EdgeConfig.from_env({"ARTIGO2MD_GATEWAY_ENGINE_KEY": ENGINE_KEY, "ARTIGO2MD_GATEWAY_API_URL": "http://api:8000"})
        self.app = create_app(config, transport=self.transport)
        self.gateway = TestClient(self.app, raise_server_exceptions=False)

    def issue(self, *projects, millis: int = 86_400_000, cap: str = "1") -> tuple[str, object]:
        return issue(self.world, list(projects), millis=millis, cap=cap)

    def close(self) -> None:
        self.api.__exit__(None, None, None)
