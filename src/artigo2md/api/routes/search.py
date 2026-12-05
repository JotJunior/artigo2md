"""`POST /v1/projects/{id}/search` (`contracts/http-index.md` §POST search; feature `document-index`, tarefa 9.2;
FR-001, FR-011 a FR-019).

Rota do índice: nasce de `index_router()` (guarda `require_real_index`, FR-033). O corpo é validado campo a campo
(422 `validation_failed` citando só o NOME do campo, nunca o valor). A consulta é dado: parâmetro posicional até o
banco, nunca texto de SQL, de fila ou de log (FR-018). A lógica está em `api/search_service.py`.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import Body, Depends, Path

from ...indexing import fusion
from ..deps import Services, get_services, index_router
from ..search_service import SearchRequest, SearchService
from .index import MAX_ID, _fields_error, _is_int, _reject_unknown, validate_document_ids

ProjectId = Annotated[int, Path(gt=0, le=MAX_ID)]
MAX_QUERY_CHARS = 1000

router = index_router(tags=["search"])


def _int_field(payload: dict[str, Any], name: str, default: int, minimum: int, maximum: int) -> int:
    if name not in payload:
        return default
    value = payload[name]
    if not _is_int(value) or not minimum <= value <= maximum:
        raise _fields_error(name, f"precisa ser um inteiro entre {minimum} e {maximum}")
    return value


def parse_search_body(body: Any) -> SearchRequest:
    if not isinstance(body, dict):
        raise _fields_error("query", "é obrigatório")
    _reject_unknown(body, {"query", "document_ids", "limit", "rerank_top_n"})
    query = body.get("query")
    if not isinstance(query, str):
        raise _fields_error("query", "precisa ser um texto")
    clean = query.strip()
    if not 1 <= len(clean) <= MAX_QUERY_CHARS:
        raise _fields_error("query", f"precisa ter entre 1 e {MAX_QUERY_CHARS} caracteres")
    try:
        clean.encode("utf-8")
    except UnicodeEncodeError:
        raise _fields_error("query", "tem um caractere inválido") from None
    if "\x00" in clean:
        raise _fields_error("query", "tem um caractere inválido")
    document_ids = validate_document_ids(body["document_ids"]) if body.get("document_ids") is not None else None
    if document_ids is not None and not document_ids:
        raise _fields_error("document_ids", "precisa ter ao menos um identificador")
    return SearchRequest(
        query=clean,
        document_ids=None if document_ids is None else tuple(document_ids),
        limit=_int_field(body, "limit", fusion.DEFAULT_LIMIT, 1, fusion.MAX_LIMIT),
        rerank_top_n=_int_field(body, "rerank_top_n", fusion.DEFAULT_RERANK_TOP_N, 0, fusion.MAX_RERANK_TOP_N),
    )


@router.post("/projects/{project_id}/search")
async def post_search(
    project_id: ProjectId,
    body: Annotated[Any, Body()] = None,
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    request = parse_search_body(body)
    return await SearchService(services).search(project_id, request)
