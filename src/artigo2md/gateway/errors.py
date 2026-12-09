"""Corpo de erro do gateway: `{"error": {"code", "message"}}` com mensagem em português (contrato externo, "Códigos de
erro"). Os códigos e as mensagens são os do contrato; nenhum texto interno (da API, de exceção ou do pedido) entra aqui."""
from __future__ import annotations

from typing import Mapping

from starlette.responses import JSONResponse

# code -> (status, mensagem). Os que a borda decide sozinha e os `gateway_*` que a API decide e o gateway repassa com a
# mensagem do contrato (o mapeamento do que vem da API está em `upstream.py`, tarefa 6.2).
ERRORS: dict[str, tuple[int, str]] = {
    "invalid_request": (400, "A requisição não está no formato esperado."),
    "gateway_token_invalid": (401, "Token inválido ou sem permissão para este acesso."),
    "gateway_project_not_allowed": (403, "O projeto informado não está liberado para este token."),
    "gateway_cost_cap_reached": (403, "O teto de custo deste token foi atingido."),
    "gateway_unpriced_limit_reached": (403, "Este token atingiu o limite de respostas sem custo calculado."),
    "gateway_rate_limited": (429, "Muitos pedidos em pouco tempo; tente de novo em alguns segundos."),
    "gateway_generation_limit": (429, "Há gerações demais em andamento para este token; aguarde uma terminar."),
    "origin_not_allowed": (403, "A origem do pedido não é permitida."),
    "not_found": (404, "Recurso não encontrado."),
    # Mensagens de `src/artigo2md/api/errors.py` (mesmo significado de `chat-http.md`). `validation_failed` e
    # `assistant_unavailable` podem chegar com a razão da API (campo; disponibilidade); os demais usam sempre esta.
    # [PROPOSTA — texto]: sem "cancele" (a mensagem da API o cita), pois o canal externo não tem cancelamento (P6).
    "conversation_busy": (409, "Esta conversa já está gerando uma resposta. Aguarde ela terminar antes de perguntar de novo."),
    "project_archived": (409, "O projeto está arquivado; desarquive para indexar ou buscar."),
    "validation_failed": (422, "Algum valor está fora do domínio aceito."),
    "assistant_unavailable": (503, "O assistente não está disponível agora."),
    "payload_too_large": (413, "O corpo da requisição excede o tamanho máximo permitido."),
    "unsupported_media_type": (415, "O corpo da requisição precisa ser application/json."),
    "internal_error": (500, "Erro interno do serviço de conversa."),
    "gateway_unavailable": (503, "O serviço de conversa não está disponível agora."),
}


def error_response(code: str, headers: Mapping[str, str] | None = None, message: str | None = None) -> JSONResponse:
    """`message` só para os códigos de mensagem variável da API (`validation_failed`, `assistant_unavailable`, ...);
    quem a passa garante que não é texto interno (ver `upstream.py`)."""
    status, fixed = ERRORS[code]
    message = fixed if message is None else message
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status, headers=dict(headers or {}))
