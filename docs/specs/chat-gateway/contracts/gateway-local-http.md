# Contrato HTTP: gestão local de tokens (chat-gateway)

**[PROPOSTA — a validar na implementação]** Rotas e campos NOVOS desta feature, na API da stack
(`src/artigo2md/api/routes/gateway_admin.py`), para o app do desktop emitir, listar e revogar tokens e ler registros de acesso
e custo por token (FR-012 a FR-014). Quem consome: a `desktop-sharing` (só o que está aqui). Entram no teste de cobertura
rotas × contrato (`tests/test_api_contract_coverage.py`). Convenções herdadas de `chat-http.md`.

## Autorização

Mesmo regime das rotas do assistente (`require_assistant_read`/`require_assistant_write`, `src/artigo2md/api/security.py:258-265`):
`Authorization: Bearer <token do app>` obrigatório; `GET` segue a regra geral de `OriginGuard`; `POST` e `DELETE` recusam
qualquer `Origin` (`403 origin_not_allowed`). Token do app ausente/diferente ⇒ `401 app_token_invalid`; não configurado ⇒ `503
assistant_not_configured`. **Estas rotas só existem na API (loopback, `127.0.0.1`); NÃO existem no gateway**, que não conhece o
token do app (FR-004, US3 cenário 5): chamar o caminho `/v1/gateway/...` no gateway responde `404 not_found`. Um token do gateway
apresentado aqui responde `401 app_token_invalid`.

## Códigos de erro

Reutilizados: `app_token_invalid`, `assistant_not_configured`, `origin_not_allowed`, `not_found` (token inexistente),
`validation_failed` (422; validade no passado ou ausente, sem projeto, projeto inexistente ou arquivado, teto não positivo,
rótulo fora de 1 a 200 caracteres), `invalid_request` (400; formato), `database_unavailable`, `internal_error`. Nenhum código
novo; mensagens em português citam só o NOME do campo, nunca valores sensíveis.

## Representação `GatewayToken`

```json
{
  "id": 1,
  "label": "string",
  "project_ids": [1, 2],
  "expires_at": "ISO-8601",
  "cost_cap_usd": "decimal em texto",
  "state": "active | expired | revoked",
  "computed_usd": "decimal em texto",
  "unpriced_responses": 0,
  "local_zero_responses": 0,
  "created_at": "ISO-8601",
  "revoked_at": "ISO-8601 | null",
  "last_used_at": "ISO-8601 | null"
}
```

`computed_usd` soma só respostas `computed`; `unknown`/`unavailable` são contadas em `unpriced_responses` e nunca somadas
(FR-015). O valor do token NUNCA aparece aqui (nem em listagem, nem em erro, nem em log).

## `POST /v1/gateway/tokens`

> **Proposta**

Corpo (`extra="forbid"`):

```json
{"label": "string", "project_ids": [1, 2], "expires_at": "ISO-8601 com fuso", "cost_cap_usd": "decimal em texto"}
```

Todos obrigatórios (FR-009). `project_ids`: ≥ 1 projeto existente e ativo, sem repetição. `expires_at` futuro. `cost_cap_usd` > 0.
`201` com `GatewayToken` mais o campo `"token": "a2m_gw_..."` — o ÚNICO momento em que o valor existe (FR-008, P5).
Emitir não é idempotente.

## `GET /v1/gateway/tokens`

> **Proposta**

`200 {"tokens": [GatewayToken]}` do mais recente ao mais antigo (por `id` decrescente), sem o valor.

## `POST /v1/gateway/tokens/{token_id}/revoke`

> **Proposta**

Sem corpo. Revoga o token a partir do pedido seguinte e cancela as gerações em andamento dele (FR-013). Idempotente: token já
revogado ⇒ `200` sem efeito novo. `200 {"token": GatewayToken, "cancelled_generations": 0}`. Token inexistente ⇒ `404 not_found`.

## `POST /v1/gateway/tokens/revoke-all`

> **Proposta**

Sem corpo. Revoga todos os tokens ativos de uma vez e cancela as gerações em andamento (FR-014). Idempotente.
`200 {"revoked_tokens": 0, "cancelled_generations": 0}`.

## `GET /v1/gateway/tokens/{token_id}/access-records`

> **Proposta**

`limit` (1 a 500, padrão 100) e `offset` (>= 0). `200`:

```json
{
  "token": GatewayToken,
  "access_records": [{
    "id": 1, "occurred_at": "ISO-8601", "method": "POST", "route": "/v1/conversations/{conversation_id}/messages",
    "status": 200, "outcome": "accepted", "origin": "IP | null", "occurrences": 1, "source": "api | gateway"
  }]
}
```

Mais recentes primeiro. `route` é o modelo da rota; nunca traz token, cabeçalho nem conteúdo de conversa (FR-021). O custo
acumulado do token vem em `token` (`computed_usd`, `unpriced_responses`). Registros de pedidos sem token reconhecido (token
inválido, rota inexistente) não pertencem a nenhum token e não são listados aqui; ficam no banco para auditoria, coalescidos e
limitados a `R` linhas (research D8; listagem global é decisão futura da `desktop-sharing`, não desta feature).

## `DELETE /v1/gateway/tokens/{token_id}/access-records`

> **Proposta**

Apaga os registros de acesso do token (P8: retenção até o usuário apagar). `204`. Não toca o token. Idempotente.
