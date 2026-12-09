"""Aplicação FastAPI do gateway (`artigo2md.gateway.app:app`; contrato `gateway-external-http.md`).

Importa só `fastapi`, `starlette` e módulos do próprio pacote: nunca `artigo2md.store`, `artigo2md.llm`, `asyncpg`,
embeddings nem conversão (FR-005). Documentação automática desligada (`/docs`, `/redoc`, `/openapi.json` => 404). Toda
rota inexistente e todo método não previsto respondem o MESMO `404 not_found` (FR-002: nenhuma outra rota existe).
"""
from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

from .config import EdgeConfig
from .edge import EdgeGuard, RefusalHook
from .errors import error_response

logger = logging.getLogger("artigo2md.gateway")


async def _not_found(_: Request, __: Exception) -> JSONResponse:
    return error_response("not_found")


async def _invalid(_: Request, __: Exception) -> JSONResponse:
    return error_response("invalid_request")  # nunca devolve o texto do erro nem o valor enviado


async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
    logger.error("gateway: erro interno (%s)", type(exc).__name__)  # só o tipo: nunca o texto nem o pedido
    return error_response("internal_error")


async def _http_exception(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    # 404 e 405 são o mesmo `not_found`: o cliente não distingue rota inexistente de método não previsto.
    return error_response("not_found" if exc.status_code in (404, 405) else "invalid_request")


def create_app(config: EdgeConfig | None = None, *, on_refusal: RefusalHook | None = None) -> FastAPI:
    """Monta a aplicação. `config=None` lê o ambiente (falha clara em português se faltar a credencial interna)."""
    effective = config if config is not None else EdgeConfig.from_env(os.environ)
    application = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, title="artigo2md-gateway")
    application.state.config = effective
    application.add_exception_handler(StarletteHTTPException, _http_exception)
    application.add_exception_handler(RequestValidationError, _invalid)
    application.add_exception_handler(Exception, _unhandled)
    application.add_middleware(EdgeGuard, allowed_origins=effective.allowed_origins, on_refusal=on_refusal)
    return application


def __getattr__(name: str) -> Any:
    """Alvo do uvicorn (`artigo2md.gateway.app:app`), criado no primeiro acesso: importar o módulo é leve e sem ambiente."""
    if name == "app":
        created = create_app()
        globals()["app"] = created
        return created
    raise AttributeError(name)
