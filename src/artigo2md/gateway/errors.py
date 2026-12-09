"""Corpo de erro do gateway: `{"error": {"code", "message"}}` com mensagem em português (contrato externo, "Códigos de
erro"). Os códigos e as mensagens são os do contrato; nenhum texto interno (da API, de exceção ou do pedido) entra aqui."""
from __future__ import annotations

from typing import Mapping

from starlette.responses import JSONResponse

# code -> (status, mensagem). Só os códigos que a borda decide sozinha; os demais chegam da API e são mapeados em
# `upstream.py` (tarefa 6.2).
ERRORS: dict[str, tuple[int, str]] = {
    "invalid_request": (400, "A requisição não está no formato esperado."),
    "origin_not_allowed": (403, "A origem do pedido não é permitida."),
    "not_found": (404, "Recurso não encontrado."),
    "payload_too_large": (413, "O corpo da requisição excede o tamanho máximo permitido."),
    "unsupported_media_type": (415, "O corpo da requisição precisa ser application/json."),
    "internal_error": (500, "Erro interno do serviço de conversa."),
    "gateway_unavailable": (503, "O serviço de conversa não está disponível agora."),
}


def error_response(code: str, headers: Mapping[str, str] | None = None) -> JSONResponse:
    status, message = ERRORS[code]
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status, headers=dict(headers or {}))
