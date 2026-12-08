"""Rotas `/v1/assistant` (`docs/specs/llm-providers/contracts/assistant-http.md`; FR-003, FR-004, FR-006, FR-013,
FR-023..FR-025, FR-028; plan SEC-01, SEC-02).

Autorização: todas as rotas exigem o token do app (`Authorization: Bearer`); as de escrita (`PUT`/`DELETE`) recusam
qualquer `Origin` (`api/security.py`). Sem token configurado na API, todas respondem 503 `assistant_not_configured` e o
resto da API segue normal. Entrada com `extra="forbid"`; saída serializada à mão (`*_to_json`): a chave nunca volta, nem
o token. Nada aqui registra em log o valor da chave, o token ou conteúdo; erros do provedor não passam por estas rotas
(não há geração nesta feature).

`artigo2md.llm` só é importado dentro dos handlers: uma API que não usa o assistente nunca o carrega.
"""
from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..deps import Services, get_services
from ..errors import ApiError
from ..security import require_assistant_read, require_assistant_write

MODEL_ID_PATTERN = r"^[A-Za-z0-9._:-]{1,128}$"  # igual a `llm._base.MODEL_ID_RE` (SEC-08); um teste confere
PROBE_TIMEOUT_S = 4.0

router = APIRouter(prefix="/assistant", tags=["assistant"])
_read = [Depends(require_assistant_read)]
_write = [Depends(require_assistant_write)]


# ── entrada ─────────────────────────────────────────────────────────────────────
class CredentialBody(BaseModel):
    """`{"api_key": "<chave>"}`. A normalização e as recusas (vazia, longa, controle) são do cofre (422)."""

    model_config = ConfigDict(extra="forbid")
    api_key: str = Field(repr=False)


class NoticeAcceptanceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: StrictInt


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["anthropic", "ollama"]
    remote_model: str = Field(pattern=MODEL_ID_PATTERN)
    local_model: str | None = Field(default=None, pattern=MODEL_ID_PATTERN)


# ── saída ───────────────────────────────────────────────────────────────────────
def credential_to_json(status: Any) -> dict[str, Any]:
    """Só `present`, `suffix` (4 últimos) e `delivered_at`; a chave nunca sai (FR-028)."""
    return {
        "present": bool(status.present),
        "suffix": status.suffix,
        "delivered_at": status.delivered_at.isoformat() if status.delivered_at else None,
    }


def settings_to_json(settings: Any) -> dict[str, Any]:
    return {"provider": settings.provider, "remote_model": settings.remote_model, "local_model": settings.local_model}


async def _notice_json(services: Services) -> dict[str, Any]:
    """Conteúdo do aviso + estado do aceite. Erro de leitura do banco vira `accepted: false` (FR-006)."""
    from ...llm.notice import NOTICE_VERSION, notice_minimum_content

    content = notice_minimum_content()
    accepted_at: str | None = None
    try:
        store = await services.get_store()
        for item in await store.list_notice_acceptances():
            if item.notice_version == NOTICE_VERSION:
                accepted_at = item.accepted_at.isoformat()
    except Exception:  # noqa: BLE001 - qualquer falha de leitura é "não aceito"; nunca 5xx neste GET
        accepted_at = None
    return {
        "version": content["version"],
        "leaves_machine": content["sends"],
        "stays_local": content["stays"],
        "accepted": accepted_at is not None,
        "accepted_at": accepted_at,
    }


# ── credencial ──────────────────────────────────────────────────────────────────
@router.put("/credential", dependencies=_write)
async def put_credential(body: CredentialBody, services: Services = Depends(get_services)) -> dict[str, Any]:
    from ...llm.credentials import CredentialInvalid

    try:
        status = services.vault.deliver(body.api_key)
    except CredentialInvalid:
        raise ApiError("credential_invalid") from None  # mensagem fixa: nada do valor enviado volta
    return credential_to_json(status)


@router.delete("/credential", dependencies=_write)
async def delete_credential(services: Services = Depends(get_services)) -> dict[str, Any]:
    services.vault.clear()  # idempotente
    return credential_to_json(services.vault.status())


@router.get("/credential", dependencies=_read)
async def get_credential(services: Services = Depends(get_services)) -> dict[str, Any]:
    return credential_to_json(services.vault.status())


# ── aviso ───────────────────────────────────────────────────────────────────────
@router.get("/notice", dependencies=_read)
async def get_notice(services: Services = Depends(get_services)) -> dict[str, Any]:
    return await _notice_json(services)


@router.put("/notice-acceptance", dependencies=_write)
async def put_notice_acceptance(
    body: NoticeAcceptanceBody, services: Services = Depends(get_services)
) -> dict[str, Any]:
    from ...llm.notice import NOTICE_VERSION

    if body.version != NOTICE_VERSION:
        raise ApiError("invalid_transition", "A versão do aviso informada não é a versão atual.")
    store = await services.get_store()
    await store.accept_notice(NOTICE_VERSION)  # banco fora: DatabaseUnavailableError -> 503 database_unavailable
    return await _notice_json(services)


# ── configurações ───────────────────────────────────────────────────────────────
@router.get("/settings", dependencies=_read)
async def get_settings(services: Services = Depends(get_services)) -> dict[str, Any]:
    store = await services.get_store()
    return settings_to_json(await store.get_assistant_settings())


@router.put("/settings", dependencies=_write)
async def put_settings(body: SettingsBody, services: Services = Depends(get_services)) -> dict[str, Any]:
    # `remote_model` fora da tabela de preços é aceito: o custo futuro dele é "unknown" (FR-013, FR-017).
    store = await services.get_store()
    return settings_to_json(await store.save_assistant_settings(body.provider, body.remote_model, body.local_model))


# ── disponibilidade e provedor local ────────────────────────────────────────────
async def _probe(services: Services) -> Any | None:
    """Sonda do Ollama com teto de 4 s; qualquer falha é `None` ("inalcançável")."""
    try:
        result = await asyncio.wait_for(services.probe_local_provider(), timeout=PROBE_TIMEOUT_S)
    except Exception:  # noqa: BLE001 - indisponível é estado, não erro
        return None
    return result


async def compute_assistant_availability(services: Services) -> Any:
    """`Availability` atual do assistente (provedor escolhido, chave, aceite e sonda do Ollama). Compartilhada com a
    pergunta do chat (`routes/conversations.py`), que a confere antes de qualquer chamada ao provedor (FR-004)."""
    from ...llm.availability import compute_availability

    async def load_settings() -> Any:
        return await (await services.get_store()).get_assistant_settings()

    async def probe() -> Any:
        result = await _probe(services)
        if result is None:
            raise ConnectionError("sonda do provedor local indisponível")  # `compute_availability` trata como inalcançável
        return result

    return await compute_availability(
        load_settings=load_settings, vault=services.vault, notice_reader=services.notice_reader, probe=probe
    )


@router.get("/availability", dependencies=_read)
async def get_availability(services: Services = Depends(get_services)) -> dict[str, Any]:
    return (await compute_assistant_availability(services)).to_json()


@router.get("/local-provider", dependencies=_read)
async def get_local_provider(services: Services = Depends(get_services)) -> dict[str, Any]:
    from datetime import datetime, timezone

    probed = await _probe(services)
    reachable = bool(probed is not None and getattr(probed, "reachable", False) is True)
    if not reachable:
        return {"reachable": False, "version": None, "models": [], "checked_at": datetime.now(timezone.utc).isoformat()}
    checked_at = getattr(probed, "checked_at", None) or datetime.now(timezone.utc)
    # A sonda só lista nomes (`/api/tags`); o suporte a ferramentas de cada modelo é lido de `/api/show` quando o
    # modelo é escolhido (`capabilities`), então aqui fica "unknown" em vez de supor (Constitution VI).
    return {
        "reachable": True,
        "version": getattr(probed, "version", None),
        "models": [{"name": name, "tools": "unknown", "streaming": "supported"} for name in getattr(probed, "models", ())],
        "checked_at": checked_at.isoformat(),
    }
