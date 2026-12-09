"""Aplicação FastAPI do gateway (`artigo2md.gateway.app:app`; contrato `gateway-external-http.md`).

Importa só `fastapi`, `starlette` e módulos do próprio pacote: nunca `artigo2md.store`, `artigo2md.llm`, `asyncpg`,
embeddings nem conversão (FR-005). Documentação automática desligada (`/docs`, `/redoc`, `/openapi.json` => 404). Toda
rota inexistente e todo método não previsto respondem o MESMO `404 not_found` (FR-002: nenhuma outra rota existe).

As cinco rotas externas estão em `routes.py`; aqui só a montagem: cliente da API, limite por origem, relator de registros de
acesso (o gancho de recusa da borda e o 404 de rota o alimentam) e o ciclo de vida do envio dos relatos.
"""
from __future__ import annotations

import logging
import os
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

from .config import EdgeConfig
from .edge import EdgeGuard, RefusalHook
from .errors import error_response
from .origin_limiter import OriginLimiter, client_origin
from .reporter import AccessReporter
from .routes import router
from .upstream import UpstreamClient, UpstreamError

logger = logging.getLogger("artigo2md.gateway")


def _report(request: Request, status: int, outcome: str) -> None:
    reporter = getattr(request.app.state, "reporter", None)
    if reporter is not None:  # best-effort: nunca altera a resposta
        reporter.report(
            method=request.method, path=request.url.path, status=status, outcome=outcome, origin=client_origin(request.scope))


async def _invalid(request: Request, __: Exception) -> JSONResponse:
    _report(request, 400, "invalid_request")
    return error_response("invalid_request")  # nunca devolve o texto do erro nem o valor enviado


async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
    logger.error("gateway: erro interno (%s)", type(exc).__name__)  # só o tipo: nunca o texto nem o pedido
    _report(request, 500, "internal_error")
    return error_response("internal_error")


async def _http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    # 404 e 405 são o mesmo `not_found`: o cliente não distingue rota inexistente de método não previsto.
    if exc.status_code in (404, 405):
        _report(request, 404, "route_not_found")  # o relator já deixa `GET /health` de fora
        return error_response("not_found")
    _report(request, 400, "invalid_request")
    return error_response("invalid_request")


async def _upstream_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, UpstreamError)
    return exc.response()  # já no formato do contrato; `Retry-After` só em `gateway_rate_limited`


def create_app(
    config: EdgeConfig | None = None, *, on_refusal: RefusalHook | None = None,
    transport: httpx.AsyncBaseTransport | None = None, clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    """Monta a aplicação. `config=None` lê o ambiente (falha clara em português se faltar a credencial interna).
    `on_refusal` é um gancho EXTRA (observação); o relator interno sempre recebe as recusas da borda. `transport` e `clock`
    existem para os testes (API falsa e relógio do limite por origem)."""
    effective = config if config is not None else EdgeConfig.from_env(os.environ)
    upstream = UpstreamClient(effective, transport=transport)
    limiter = OriginLimiter(effective.origin_limit, effective.origin_window_seconds, effective.max_tracked_origins, clock)
    reporter = AccessReporter(
        upstream.send_access_records, queue_size=effective.report_queue_size, batch_size=effective.report_batch_size,
        flush_seconds=effective.report_flush_seconds, coalesce_seconds=effective.origin_window_seconds)

    def refusal(code: str, status: int, scope: Any) -> None:
        reporter.on_refusal(code, status, scope)  # nunca levanta
        if on_refusal is not None:
            on_refusal(code, status, scope)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        reporter.start()
        try:
            yield
        finally:
            await reporter.aclose()
            await upstream.aclose()

    application = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, title="artigo2md-gateway", lifespan=lifespan,
        redirect_slashes=False)  # `/health/` e afins são 404 uniforme, nunca um redirecionamento
    application.state.config = effective
    application.state.upstream = upstream
    application.state.limiter = limiter
    application.state.reporter = reporter
    application.add_exception_handler(StarletteHTTPException, _http_exception)
    application.add_exception_handler(RequestValidationError, _invalid)
    application.add_exception_handler(UpstreamError, _upstream_error)
    application.add_exception_handler(Exception, _unhandled)
    application.add_middleware(EdgeGuard, allowed_origins=effective.allowed_origins, on_refusal=refusal)
    application.include_router(router)
    return application


def __getattr__(name: str) -> Any:
    """Alvo do uvicorn (`artigo2md.gateway.app:app`), criado no primeiro acesso: importar o módulo é leve e sem ambiente."""
    if name == "app":
        created = create_app()
        globals()["app"] = created
        return created
    raise AttributeError(name)
