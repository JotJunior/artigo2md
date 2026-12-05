"""Status e listagem do índice de um projeto (`contracts/http-index.md`, §GET /index e §GET /index/documents;
FR-016, FR-020, FR-021, FR-022; data-model.md §Categoria do documento).

Tudo é calculado do estado gravado (nunca de contador em memória, FR-021): cada documento cai em exatamente uma
categoria, então `eligible = indexed + failed + pending + in_progress + outdated` e
`total = eligible + not_eligible + absent`. Documento `absent` aparece com o indicador e NÃO é filtrado (FR-031,
dec-058); documento parcial (run aberta sem ponteiro ativo) nunca conta como `indexed`.

Rotas do índice nascem de `index_router()` (guarda `require_real_index`, FR-033). Nenhuma mensagem leva texto de
trecho, caminho interno ou erro bruto do driver (FR-040): os motivos de falha são os textos fixos em português gravados
pelo serviço de indexação.
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import Body, Depends, Path, Query, Request, Response

from ...store.models import INDEX_DOCUMENT_STATES
from ..deps import Services, get_services, index_router
from ..errors import ApiError
from ..index_actions import (
    ELIGIBLE_STATES,
    MAX_DOCUMENT_IDS,
    SAMPLE_SIZE,
    TO_INDEX_STATES,
    propose_sample,
    start_request_documents,
)
from ..index_service import STATUS_INDEXED_EMPTY, STATUS_NOT_ELIGIBLE, not_eligible_reason
from ..index_support import ensure_project_writable
from ..removal_guard import ORIGIN_API, authorize_removal, read_presented

MAX_ID = 2**63 - 1  # bigint do banco
DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 500  # mesmo teto da listagem de histórico (`MAX_INDEX_DOCUMENTS_PAGE` do store)

ProjectId = Annotated[int, Path(gt=0, le=MAX_ID)]
DocumentId = Annotated[int, Path(gt=0, le=MAX_ID)]

router = index_router(tags=["index"])

# Motivos de inaptidão (FR-002): o documento precisa ser reprocessado para ser indexado.
NOT_ELIGIBLE_MESSAGES = {
    "no_result": "O documento ainda não tem uma conversão concluída; converta-o para poder indexá-lo.",
    "no_page_map": "O documento foi convertido sem o mapa de páginas e precisa ser reprocessado para ser indexado.",
    "page_map_unavailable": "O mapa de páginas do documento não está disponível; ele precisa ser reprocessado "
                            "para ser indexado.",
}
FAILED_FALLBACK_MESSAGE = "A indexação do documento falhou. Tente indexar de novo."


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def bounded_int(name: str, raw: str | None, *, default: int, minimum: int, maximum: int) -> int:
    """Parâmetro de consulta inteiro: fora do domínio → 422 `validation_failed` citando o campo, nunca o valor."""
    if raw is None:
        return default
    text = raw.strip()
    digits = text[1:] if text[:1] in "+-" else text
    if not digits.isascii() or not digits.isdigit() or not minimum <= int(text) <= maximum:
        raise ApiError("validation_failed", f"O campo {name} precisa ser um inteiro entre {minimum} e {maximum}.")
    return int(text)


def embedding_model_to_json(model: Any) -> dict[str, Any]:
    return {"name": model.name, "revision": model.revision, "dimension": model.dimension}


def counts_to_json(states: list[Any]) -> dict[str, int]:
    """Soma das categorias já calculadas do estado gravado: cada documento está em exatamente uma delas, logo
    `eligible = indexed + failed + pending + in_progress + outdated` e `total = eligible + not_eligible + absent`."""
    def count(name: str) -> int:
        return sum(1 for item in states if item.state == name)

    indexed, failed, pending = count("indexed"), count("failed"), count("pending")
    in_progress, outdated = count("in_progress"), count("outdated")
    eligible = indexed + failed + pending + in_progress + outdated
    not_eligible, absent = count("not_eligible"), count("absent")
    return {
        "total": eligible + not_eligible + absent, "eligible": eligible, "indexed": indexed, "failed": failed,
        "pending": pending, "in_progress": in_progress, "outdated": outdated,
        "not_eligible": not_eligible, "absent": absent,
    }


def current_request_to_json(progress: Any | None) -> dict[str, Any] | None:
    if progress is None:
        return None
    request = progress.request
    return {"id": request.id, "kind": request.kind, "done": progress.done, "total": request.document_count}


def status_to_json(project_id: int, model: Any, states: list[Any], settings: Any, progress: Any | None) -> dict[str, Any]:
    return {
        "project_id": project_id,
        "embedding_model": embedding_model_to_json(model),
        "counts": counts_to_json(states),
        "searchable_chunks": sum(item.searchable_chunks for item in states),
        "auto_index": settings.auto_index,
        "full_load_confirmed_at": _iso(settings.full_load_confirmed_at),
        "current_request": current_request_to_json(progress),
    }


def document_state_to_json(item: Any) -> dict[str, Any]:
    message: str | None = None
    if item.state == "not_eligible":
        message = NOT_ELIGIBLE_MESSAGES.get(item.reason or "", NOT_ELIGIBLE_MESSAGES["no_page_map"])
    elif item.state == "failed":
        message = item.last_error_message or FAILED_FALLBACK_MESSAGE
    return {
        "document_id": item.document_id,
        "path": item.path,
        "state": item.state,
        "reason": item.reason,
        "message": message,
        "attempts": item.last_attempts,
        "failed_at": _iso(item.last_finished_at) if item.state == "failed" else None,
        "indexed_job_id": item.active_job_id,
        "chunk_count": item.searchable_chunks,
    }


async def read_index_status(services: Services, project_id: int) -> dict[str, Any]:
    """Objeto de `GET /index` (reaproveitado por `PATCH /index/settings`, tarefa 8.7)."""
    model = await services.get_embedding_model()
    store = await services.get_store()
    async with store.transaction() as session:  # uma só fotografia do estado gravado
        states = await session.list_index_documents(project_id, model.id)
        settings = await session.get_index_settings(project_id)
        progress = await session.get_current_index_request(project_id)
    return status_to_json(project_id, model, states, settings, progress)


@router.get("/projects/{project_id}/index")
async def get_index_status(project_id: ProjectId, services: Services = Depends(get_services)) -> dict[str, Any]:
    return await read_index_status(services, project_id)


@router.get("/projects/{project_id}/index/documents")
async def list_index_documents(
    project_id: ProjectId,
    limit: Annotated[str | None, Query()] = None,
    offset: Annotated[str | None, Query()] = None,
    state: Annotated[str | None, Query()] = None,
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    page_limit = bounded_int("limit", limit, default=DEFAULT_PAGE_LIMIT, minimum=1, maximum=MAX_PAGE_LIMIT)
    page_offset = bounded_int("offset", offset, default=0, minimum=0, maximum=MAX_ID)
    if state is not None and state not in INDEX_DOCUMENT_STATES:
        raise ApiError("validation_failed", "O campo state tem um valor que não é uma categoria do índice.")
    model = await services.get_embedding_model()
    store = await services.get_store()
    async with store.transaction() as session:
        selected = await session.list_index_documents(project_id, model.id, state=state)  # ordem por document_id
    page = selected[page_offset:page_offset + page_limit]
    return {
        "documents": [document_state_to_json(item) for item in page],
        "total": len(selected),
        "limit": page_limit,
        "offset": page_offset,
    }


# ── amostra e carga completa (FR-024 a FR-026) ──────────────────────────────────
ESTIMATE_LABEL = "estimativa derivada do medido"
MESSAGE_SAMPLE_IN_PROGRESS = "Já existe uma amostra em curso; aguarde ela terminar para pedir outra."
MESSAGE_NO_ELIGIBLE = "O projeto não tem documentos aptos para indexar."


def _fields_error(field: str, problem: str) -> ApiError:
    """422 `validation_failed` que cita só o NOME do campo, nunca o valor enviado."""
    return ApiError("validation_failed", f"O campo {field} {problem}.")


def _reject_unknown(body: dict[str, Any], allowed: set[str]) -> None:
    for key in body:
        if key not in allowed:
            raise ApiError("validation_failed", "O corpo da requisição tem um campo desconhecido.")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_document_ids(value: Any, *, field: str = "document_ids") -> list[int]:
    """Lista de até 100 identificadores inteiros positivos e distintos; qualquer outra coisa → 422 citando o campo."""
    if not isinstance(value, list):
        raise _fields_error(field, "precisa ser uma lista de identificadores")
    if len(value) > MAX_DOCUMENT_IDS:
        raise _fields_error(field, f"aceita no máximo {MAX_DOCUMENT_IDS} identificadores")
    if not all(_is_int(item) and 0 < item <= MAX_ID for item in value):
        raise _fields_error(field, "precisa ter só identificadores inteiros positivos")
    if len(set(value)) != len(value):
        raise _fields_error(field, "não pode repetir identificadores")
    return list(value)


async def _read_sample_inputs(services: Services, project_id: int) -> tuple[Any, list[Any], Any, list[Any]]:
    model = await services.get_embedding_model()
    store = await services.get_store()
    async with store.transaction() as session:
        states = await session.list_index_documents(project_id, model.id)
        settings = await session.get_index_settings(project_id)
        facts = await session.list_index_sample_facts(project_id)
    return model, states, settings, facts


def _eligible_facts(states: list[Any], facts: list[Any]) -> list[Any]:
    eligible = {item.document_id for item in states if item.state in ELIGIBLE_STATES}
    return [fact for fact in facts if fact.document_id in eligible]


@router.get("/projects/{project_id}/index/sample-proposal")
async def get_sample_proposal(project_id: ProjectId, services: Services = Depends(get_services)) -> dict[str, Any]:
    _, states, _, facts = await _read_sample_inputs(services, project_id)
    eligible = _eligible_facts(states, facts)
    return {
        "document_ids": propose_sample(eligible),
        "size": SAMPLE_SIZE,
        "eligible": len(eligible),
        "is_full_load": len(eligible) <= SAMPLE_SIZE,
    }


@router.post("/projects/{project_id}/index/sample", status_code=202)
async def post_sample(
    project_id: ProjectId,
    body: Annotated[dict[str, Any] | None, Body()] = None,
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    store = await services.get_store()
    await ensure_project_writable(store, project_id)
    payload = body or {}
    _reject_unknown(payload, {"document_ids"})
    chosen_ids = validate_document_ids(payload["document_ids"]) if "document_ids" in payload else None
    services.get_index_broker()  # fila fora do ar: 503 antes de abrir qualquer pedido
    model = await services.get_embedding_model()
    async with store.transaction() as session:
        states = await session.list_index_documents(project_id, model.id)
        settings = await session.get_index_settings(project_id)
        facts = await session.list_index_sample_facts(project_id)
        if settings.sample_request_id is not None:
            running = await session.get_index_request(settings.sample_request_id)
            if running is not None and running.finished_at is None:  # block-009: amostra em curso segue
                raise ApiError("invalid_transition", MESSAGE_SAMPLE_IN_PROGRESS)
        eligible = _eligible_facts(states, facts)
        if not eligible:
            raise ApiError("invalid_transition", MESSAGE_NO_ELIGIBLE)
        is_full_load = len(eligible) <= SAMPLE_SIZE
        eligible_ids = {fact.document_id for fact in eligible}
        if is_full_load:  # a amostra é a própria carga completa (FR-024): todos os aptos entram
            chosen = sorted(eligible_ids)
        elif chosen_ids is None:
            chosen = propose_sample(eligible)
        else:
            if not set(chosen_ids) <= eligible_ids:
                raise _fields_error("document_ids", "só aceita documentos aptos deste projeto")
            chosen = sorted(chosen_ids)
        by_state = {item.document_id: item.state for item in states}
        targets = [document_id for document_id in chosen if by_state[document_id] in TO_INDEX_STATES]
        request = await session.create_index_request(project_id, "sample", len(targets))
        await session.update_index_settings(
            project_id, set_sample=True, sample_request_id=request.id, confirm_full_load=is_full_load
        )
    await start_request_documents(services, request.id, targets)
    return {"request_id": request.id, "kind": "sample", "document_count": len(targets), "is_full_load": is_full_load}


@router.get("/projects/{project_id}/index/sample")
async def get_sample_result(project_id: ProjectId, services: Services = Depends(get_services)) -> dict[str, Any]:
    model, states, settings, _ = await _read_sample_inputs(services, project_id)
    if settings.sample_request_id is None:
        raise ApiError("not_found")
    store = await services.get_store()
    async with store.transaction() as session:
        request = await session.get_index_request(settings.sample_request_id)
        measures = await session.get_index_request_measures(settings.sample_request_id)
    if request is None:
        raise ApiError("not_found")
    documents = request.document_count
    eligible = sum(1 for item in states if item.state in ELIGIBLE_STATES)
    remaining = max(eligible - documents, 0)
    factor = 0.0 if documents == 0 else remaining / documents
    return {
        "request_id": request.id,
        "finished": request.finished_at is not None,
        "documents": documents,
        "indexed": measures.succeeded,
        "failed": measures.failed,
        "failure_rate": 0.0 if documents == 0 else measures.failed / documents,
        "measured": {"seconds": measures.seconds, "bytes": measures.bytes, "chunks": measures.chunks},
        "full_load_estimate": {
            "label": ESTIMATE_LABEL,
            "documents": remaining,
            "seconds": measures.seconds * factor,
            "bytes": int(measures.bytes * factor),
        },
    }


@router.post("/projects/{project_id}/index/full-load", status_code=202)
async def post_full_load(
    project_id: ProjectId,
    body: Annotated[dict[str, Any] | None, Body()] = None,
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    store = await services.get_store()
    await ensure_project_writable(store, project_id)
    payload = body or {}
    _reject_unknown(payload, {"confirm", "sample_request_id"})
    if payload.get("confirm") is not True:  # literalmente `true` (FR-026)
        raise _fields_error("confirm", "precisa ser true para confirmar a carga completa")
    sample_id = payload.get("sample_request_id")
    if not _is_int(sample_id) or not 0 < sample_id <= MAX_ID:
        raise _fields_error("sample_request_id", "precisa ser o identificador inteiro da amostra corrente")
    services.get_index_broker()
    model = await services.get_embedding_model()
    async with store.transaction() as session:
        settings = await session.get_index_settings(project_id)
        sample = None if settings.sample_request_id is None else await session.get_index_request(
            settings.sample_request_id
        )
        if settings.full_load_confirmed_at is None and (sample is None or sample.finished_at is None):
            raise ApiError("index_sample_required")
        if settings.sample_request_id != sample_id:
            raise _fields_error("sample_request_id", "não é a amostra corrente do projeto")
        if settings.full_load_confirmed_at is not None:  # block-009: idempotente, devolve o pedido existente
            existing = await session.get_latest_index_request(project_id, "full_load") or sample
            return {"request_id": existing.id, "kind": existing.kind, "document_count": existing.document_count}
        states = await session.list_index_documents(project_id, model.id)
        in_sample = set(await session.list_index_request_document_ids(sample_id))
        targets = [item.document_id for item in states if item.state in TO_INDEX_STATES
                   and item.document_id not in in_sample]  # só aptos fora da amostra; a amostra não é reindexada
        request = await session.create_index_request(project_id, "full_load", len(targets))
        await session.update_index_settings(project_id, confirm_full_load=True)
    await start_request_documents(services, request.id, targets)
    return {"request_id": request.id, "kind": "full_load", "document_count": len(targets)}


# ── indexar documento, nova tentativa e configurações (FR-009, FR-010, FR-023, FR-032, FR-036) ──────────────
MESSAGE_NOT_ELIGIBLE = "O documento não está apto para indexar: ele precisa ser reprocessado."
MESSAGE_NO_FAILED = "O projeto não tem documentos com falha para tentar de novo."
MESSAGE_RETRY_ONLY_FAILED = "só aceita documentos deste projeto cuja indexação falhou"


@router.post("/documents/{document_id}/index", status_code=202)
async def post_document_index(
    document_id: DocumentId, response: Response, services: Services = Depends(get_services)
) -> dict[str, Any]:
    """Indexa (ou reindexa, se `outdated`) um documento. Não aciona a trava (FR-032)."""
    store = await services.get_store()
    document = await store.get_document(document_id)  # 404
    await ensure_project_writable(store, document.project_id)
    services.get_index_broker()
    model = await services.get_embedding_model()
    async with store.transaction() as session:
        settings = await session.get_index_settings(document.project_id)
        pointer = await session.get_index_document(document_id)
        if settings.full_load_confirmed_at is None:
            # Antes da carga completa só a amostra corrente (ou o que já está indexado) pode ser indexado (FR-026).
            in_sample = settings.sample_request_id is not None and document_id in set(
                await session.list_index_request_document_ids(settings.sample_request_id)
            )
            if not in_sample and (pointer is None or pointer.active_run_id is None):
                raise ApiError("index_full_load_not_confirmed")
        result = await session.get_document_result(document_id)
        if not_eligible_reason(result) is not None:
            raise ApiError("invalid_transition", MESSAGE_NOT_ELIGIBLE)
        if pointer is not None and pointer.active_run_id is not None:
            active = await session.get_index_run(pointer.active_run_id)
            if active.job_id == result.job_id and active.embedding_model_id == model.id:
                response.status_code = 200  # idempotência por documento e resultado vigente (FR-009)
                return {"run_id": pointer.active_run_id, "status": "succeeded"}
        open_run = await session.get_open_index_run(document_id)
        if open_run is not None:  # FR-010: devolve a run existente
            return {"request_id": open_run.request_id, "run_id": open_run.id, "status": open_run.status}
        request = await session.create_index_request(document.project_id, "document", 1)
    [outcome] = await start_request_documents(services, request.id, [document_id])
    if outcome.status == STATUS_NOT_ELIGIBLE:
        raise ApiError("invalid_transition", MESSAGE_NOT_ELIGIBLE)
    run = outcome.run
    if outcome.status == STATUS_INDEXED_EMPTY:
        response.status_code = 200
        return {"run_id": run.id, "status": "succeeded"}
    return {"request_id": run.request_id, "run_id": run.id, "status": run.status}


@router.post("/projects/{project_id}/index/retry", status_code=202)
async def post_retry(
    project_id: ProjectId,
    body: Annotated[dict[str, Any] | None, Body()] = None,
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    store = await services.get_store()
    await ensure_project_writable(store, project_id)
    payload = body or {}
    _reject_unknown(payload, {"document_ids"})
    explicit = validate_document_ids(payload["document_ids"]) if "document_ids" in payload else None
    services.get_index_broker()
    model = await services.get_embedding_model()
    async with store.transaction() as session:
        states = await session.list_index_documents(project_id, model.id)
        failed = {item.document_id for item in states if item.state == "failed"}
        open_retry = await session.get_latest_index_request(project_id, "retry")
        if open_retry is not None and open_retry.finished_at is not None:
            open_retry = None
        if open_retry is not None:  # block-009: pedido equivalente em curso devolve o existente
            started = set(await session.list_index_request_document_ids(open_retry.id))
            if (explicit is not None and set(explicit) == started) or (explicit is None and not failed):
                return {"request_id": open_retry.id, "document_count": open_retry.document_count}
        if explicit is None:
            if not failed:
                raise ApiError("invalid_transition", MESSAGE_NO_FAILED)
            targets = sorted(failed)
        else:
            if not set(explicit) <= failed:
                raise _fields_error("document_ids", MESSAGE_RETRY_ONLY_FAILED)
            targets = sorted(explicit)
        request = await session.create_index_request(project_id, "retry", len(targets))
    await start_request_documents(services, request.id, targets)
    return {"request_id": request.id, "document_count": len(targets)}


@router.patch("/projects/{project_id}/index/settings")
async def patch_index_settings(
    project_id: ProjectId,
    body: Annotated[dict[str, Any] | None, Body()] = None,
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    store = await services.get_store()
    await ensure_project_writable(store, project_id)
    payload = body or {}
    _reject_unknown(payload, {"auto_index"})
    if not isinstance(payload.get("auto_index"), bool):
        raise _fields_error("auto_index", "precisa ser verdadeiro ou falso")
    await store.update_index_settings(project_id, auto_index=payload["auto_index"])
    return await read_index_status(services, project_id)


# ── trava contra remoção em massa (FASE 10; FR-027 a FR-032) ─────────────────────────────────────────────────
MESSAGE_NOTHING_TO_REBUILD = "O projeto não tem documentos indexados para reindexar."
MESSAGE_REBUILD_NOT_READY = "Nenhum documento indexado está livre para ser reindexado agora."
REBUILDABLE_STATES = ("indexed", "outdated")  # com trechos ativos e sem run aberta (FR-010)


@router.delete("/projects/{project_id}/index", status_code=204)
async def delete_index(
    project_id: ProjectId, request: Request, services: Services = Depends(get_services)
) -> Response:
    """Apaga o índice inteiro do projeto, sempre sob a trava quando há algo indexado (FR-027). Permitido em projeto
    arquivado (block-010). Recusa sem confirmação: 409 com `confirmation` e nada apagado; confirmação válida: 204."""
    store = await services.get_store()
    await ensure_project_writable(store, project_id, allow_archived=True)
    presented = read_presented(request.headers)
    refusal: ApiError | None = None
    async with store.transaction() as session:
        scope = await session.lock_index_removal_scope(project_id)
        refusal = await authorize_removal(
            session, project_id, "delete_index", indexed_documents=scope.documents,
            removing_documents=scope.documents, removing_chunks=scope.chunks, presented=presented,
        )
        if refusal is None:
            await session.delete_project_index(project_id)
            if scope.documents:
                await session.record_index_removal(
                    project_id, "delete_index", scope.documents, scope.chunks, ORIGIN_API
                )
    if refusal is not None:  # a recusa já foi gravada (COMMIT acima); só agora o erro sai
        raise refusal
    return Response(status_code=204)


@router.post("/projects/{project_id}/index/rebuild", status_code=202)
async def post_rebuild(
    project_id: ProjectId, request: Request, services: Services = Depends(get_services)
) -> dict[str, Any]:
    """Reindexação em massa sob a mesma trava e os mesmos cabeçalhos do DELETE. Os trechos antigos seguem
    pesquisáveis (ponteiro ativo) até a troca atômica de cada documento. Pedido `rebuild` em curso: devolve o
    existente ANTES de conferir a trava, sem emitir confirmação nem consumir token (block-009)."""
    store = await services.get_store()
    await ensure_project_writable(store, project_id)
    presented = read_presented(request.headers)
    services.get_index_broker()  # fila fora do ar: 503 antes de abrir qualquer pedido
    model = await services.get_embedding_model()
    refusal: ApiError | None = None
    async with store.transaction() as session:
        scope = await session.lock_index_removal_scope(project_id)
        running = await session.get_latest_index_request(project_id, "rebuild")
        if running is not None and running.finished_at is None:
            return {"request_id": running.id, "document_count": running.document_count}
        if scope.documents == 0:
            raise ApiError("invalid_transition", MESSAGE_NOTHING_TO_REBUILD)
        states = await session.list_index_documents(project_id, model.id)
        targets = [item.document_id for item in states if item.state in REBUILDABLE_STATES]
        if not targets:
            raise ApiError("invalid_transition", MESSAGE_REBUILD_NOT_READY)
        refusal = await authorize_removal(
            session, project_id, "rebuild_index", indexed_documents=scope.documents,
            removing_documents=scope.documents, removing_chunks=scope.chunks, presented=presented,
        )
        if refusal is None:
            rebuild = await session.create_index_request(project_id, "rebuild", len(targets))
            await session.record_index_removal(project_id, "rebuild_index", scope.documents, scope.chunks, ORIGIN_API)
    if refusal is not None:
        raise refusal
    await start_request_documents(services, rebuild.id, targets)
    return {"request_id": rebuild.id, "document_count": len(targets)}
