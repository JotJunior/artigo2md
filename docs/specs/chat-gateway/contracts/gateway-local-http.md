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

## Conversas externas no app (tarefa 1.8, CHK046)

Nenhuma rota nova: o app identifica as conversas externas pelo campo aditivo `gateway_token_id` da representação `Conversation` de
`GET /v1/conversations` e `GET /v1/conversations/{conversation_id}` (`chat-http.md`, emenda desta feature (a emenda em `docs/specs/chat-engine/contracts/chat-http.md` é aplicada junto da implementação, tarefa 4.2.2: o teste `tests/test_api_chat_contract.py` exige que todo campo do contrato seja observado, então antecipar o campo no contrato quebraria a suíte); `null` = conversa do app).
Agrupar por token, avisar e filtrar são da `desktop-sharing`.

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
  "unpriced_limit": 3,
  "local_zero_responses": 0,
  "blocked_reason": "cost_cap_reached | unpriced_limit_reached | null",
  "created_at": "ISO-8601",
  "revoked_at": "ISO-8601 | null",
  "last_used_at": "ISO-8601 | null"
}
```

`computed_usd` soma só respostas `computed`; `unknown`/`unavailable` são contadas em `unpriced_responses` e nunca somadas
(FR-015). `unpriced_limit` é o valor de N em vigor (a configuração da API, FR-017; o exemplo `3` é só ilustração do padrão de research D10).
`blocked_reason` (campo derivado, **[PROPOSTA]**, tarefa 1.6, CHK069) diz por que um token `active` está recusando novas perguntas:
`cost_cap_reached` se `computed_usd >= cost_cap_usd`; senão `unpriced_limit_reached` se `unpriced_responses >= unpriced_limit`;
senão `null` (mesma precedência de E9 antes de E10). Vale `null` quando `state` não é `active` (`state` não muda: continua só
`active | expired | revoked`). Um token bloqueado ainda lê as próprias conversas. **Como o dono reabilita**: (a) emitir outro token
(o bloqueio é do token, sem edição de teto nem de escopo: não existe rota de edição) ou (b) apagar conversas externas desse token
pelo app: como `computed_usd`, `unpriced_responses` e `active_generations` são derivados das mensagens das conversas do token, apagar
conversas reduz também a contagem de respostas sem custo calculado (FR-017), não só o custo calculado, e pode desbloquear o token
sem reemitir. A `desktop-sharing` deve avisar que apagar conversas devolve orçamento ao token.

O valor do token NUNCA aparece aqui (nem em listagem, nem em erro, nem em log).

## `POST /v1/gateway/tokens`

> **Implementada** (chat-gateway, fase 5)

Corpo (`extra="forbid"`):

```json
{"label": "string", "project_ids": [1, 2], "expires_at": "ISO-8601 com fuso", "cost_cap_usd": "decimal em texto"}
```

Todos obrigatórios (FR-009). **Limites superiores** (tarefa 1.9.2, dec-044; **[POLÍTICA — operador, dec-035]**): `expires_at` no máximo 90 dias após a emissão (`ARTIGO2MD_GATEWAY_MAX_VALIDITY_DAYS`) e `cost_cap_usd` no máximo US$ 10 (`ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD`); acima ⇒ `422 validation_failed` citando só o nome do campo. `project_ids`: ≥ 1 projeto existente e ativo, sem repetição. `expires_at` futuro. `cost_cap_usd` > 0.

**Formato de `cost_cap_usd` na entrada** (tarefa 1.7, dec-042, CHK045; [PROPOSTA]): string JSON (um número JSON ⇒ `400 invalid_request`,
tipo errado) com decimal em notação simples: dígitos, ponto opcional como separador e 1 a 6 casas decimais depois dele; sem sinal, sem
expoente (`1e2`), sem espaço, sem separador de milhar, sem vírgula, sem `NaN`/`Infinity`; pelo menos um dígito antes do ponto (`"0.5"`,
não `".5"`). Exemplos válidos: `"5"`, `"5.25"`, `"0.000001"`. Valor `0` (`"0"`, `"0.00"`), negativo e formato fora disso ⇒ `422
validation_failed`, mensagem em português citando só o nome do campo. Valor máximo: o limite superior de teto por emissão
`ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD` (valor decidido pelo operador na tarefa 1.9, [POLÍTICA — operador, dec-035]); acima dele ⇒ `422
validation_failed`. A resposta devolve o teto no mesmo formato do custo da chat-engine (decimal em texto sem notação científica, como
`format_amount` de `src/artigo2md/api/chat/cost.py:39-43`). As 6 casas são proposta do plan sem fonte externa (a precisão do banco é
`numeric`, sem limite próprio) e valem como limite de entrada, não de armazenamento.
`201` com `GatewayToken` mais o campo `"token": "a2m_gw_..."` — o ÚNICO momento em que o valor existe (FR-008, P5).
Emitir não é idempotente.

## `GET /v1/gateway/tokens`

> **Implementada** (chat-gateway, fase 5)

Parâmetros `limit` (1 a 500, padrão 100) e `offset` (>= 0): os valores de `DEFAULT_PAGE`/`MAX_PAGE` de `src/artigo2md/api/routes/conversations.py:39-41`; valor fora da faixa ⇒ `422 validation_failed`. `200 {"tokens": [GatewayToken]}` do mais recente ao mais antigo (por `id` decrescente), sem o valor. **Paginado, sem teto de tokens** (tarefa 1.7, dec-042, CHK064): não há limite global de tokens ativos (aceito pelo operador, CHK025, dec-035), então a listagem precisa de paginação.

## `POST /v1/gateway/tokens/{token_id}/revoke`

> **Implementada** (chat-gateway, fase 5)

Sem corpo. Revoga o token a partir do pedido seguinte e cancela as gerações em andamento dele (FR-013). Idempotente: token já
revogado ⇒ `200` sem efeito novo. `200 {"token": GatewayToken, "cancelled_generations": 0}`. Token inexistente ⇒ `404 not_found`.

## `POST /v1/gateway/tokens/revoke-all`

> **Implementada** (chat-gateway, fase 5)

Sem corpo. Revoga todos os tokens ativos de uma vez e cancela as gerações em andamento (FR-014). Idempotente.
`200 {"revoked_tokens": 0, "cancelled_generations": 0}`.

## `GET /v1/gateway/tokens/{token_id}/access-records`

> **Implementada** (chat-gateway, fase 5)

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

Mais recentes primeiro. `outcome` é de lista fechada de 22 valores (`data-model.md`, AccessRecord); `method` é de conjunto fixo. `route` é o modelo da rota; nunca traz token, cabeçalho nem conteúdo de conversa (FR-021). O custo
acumulado do token vem em `token` (`computed_usd`, `unpriced_responses`). Registros de pedidos sem token reconhecido (token
inválido, rota inexistente) não pertencem a nenhum token e não são listados aqui; ficam no banco para auditoria, coalescidos e
limitados a `R` linhas (research D8; listagem global é decisão futura da `desktop-sharing`, não desta feature).

## `DELETE /v1/gateway/tokens/{token_id}/access-records`

> **Implementada** (chat-gateway, fase 5)

Apaga os registros de acesso do token (P8: retenção até o usuário apagar). `204`. Os registros incluem o IP de origem (dado pessoal de terceiros, P8); os registros SEM token não são alcançados por esta rota e ficam limitados a `R` linhas (tarefa 1.9.6, dec-048). Não toca o token. Idempotente.
