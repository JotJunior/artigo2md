"""Rotas de negócio da API sob o prefixo `/v1` (`contracts/http-api.md`, "Versionamento").

`v1_router` é o único ponto de registro: cada grupo de recurso (projetos, documentos, jobs, eventos) inclui o seu
roteador aqui nas fases seguintes. O `/health` NÃO fica neste roteador (sem prefixo, inalterado — FR-033).
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter

V1_PREFIX = "/v1"


def build_v1_router() -> APIRouter:
    """Roteador `/v1` com os grupos de recurso já incluídos. Importação preguiçosa: os módulos de rota carregam
    `deps`/`errors` (e, via eles, o pacote `store`), o que `artigo2md.api.app` não pode fazer no import."""
    from . import (
        assistant, conversations, documents, events, gateway_admin, gateway_engine, index, jobs, projects, results, search,
        status,
    )

    router = APIRouter(prefix=V1_PREFIX)
    router.include_router(projects.router)
    router.include_router(documents.router)
    router.include_router(jobs.router)
    router.include_router(events.router)
    router.include_router(results.router)
    router.include_router(status.router)
    router.include_router(assistant.router)
    router.include_router(index.router)
    router.include_router(search.router)
    router.include_router(conversations.router)
    router.include_router(gateway_engine.router)
    router.include_router(gateway_admin.router)
    assert_index_routes_guarded(router)
    return router


def _depends_on(dependant: Any, call: Any) -> bool:
    return any(item.call is call or _depends_on(item, call) for item in dependant.dependencies)


def iter_api_routes(router: Any) -> Iterator[Any]:
    """Todas as `APIRoute` do roteador, descendo nos roteadores incluídos (o FastAPI recente guarda `include_router`
    como `_IncludedRouter` com `original_router`, em vez de copiar as rotas)."""
    from fastapi.routing import APIRoute

    for route in router.routes:
        if isinstance(route, APIRoute):
            yield route
        else:
            inner = getattr(route, "original_router", None)
            if inner is not None:
                yield from iter_api_routes(inner)


def assert_index_routes_guarded(router: APIRouter) -> None:
    """FR-033: toda rota cujo caminho tem o segmento `index` ou `search` MUST depender de `require_real_index`.

    Falha na montagem da API (não em produção, sob requisição) se alguma ficar sem a guarda: uma rota nova do índice
    esquecida não chega a servir um banco marcado como índice de teste. Quem guarda por outro meio (por exemplo
    `include_router(dependencies=...)`) também é recusado: o contrato é usar `index_router()`."""
    from ..deps import require_real_index

    unguarded = [
        f"{sorted(route.methods or [])} {route.path}"
        for route in iter_api_routes(router)
        if {"index", "search"} & set(route.path.split("/")) and not _depends_on(route.dependant, require_real_index)
    ]
    if unguarded:
        raise RuntimeError(
            "Rotas do índice ou da busca sem a guarda `require_real_index` (use `index_router()`): "
            + ", ".join(unguarded)
        )
