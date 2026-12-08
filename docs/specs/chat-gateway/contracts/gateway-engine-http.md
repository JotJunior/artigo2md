# Contrato HTTP: rotas internas gateway → API (chat-gateway)

**[PROPOSTA — a validar na implementação]** Rotas, cabeçalhos e códigos NOVOS desta feature. São rotas REAIS registradas na API
da stack (`src/artigo2md/api/routes/gateway_engine.py`), usadas só pelo serviço `gateway` pela rede do compose; por isso entram no
teste de cobertura rotas × contrato da API (`tests/test_api_contract_coverage.py`, que passa a ler este arquivo) como os demais
contratos (`chat-http.md`, `assistant-http.md`). Convenções herdadas de `docs/specs/chat-engine/contracts/chat-http.md`.

## Autorização (research D2)

Toda rota deste arquivo exige a **credencial interna**: `Authorization: Bearer <ARTIGO2MD_GATEWAY_ENGINE_KEY>`, comparada em tempo
constante (`tokens_match`). A API só habilita estas rotas quando a credencial está configurada, tem ao menos 16 caracteres e é
**diferente do token do app**; caso contrário responde `503 gateway_not_configured`.

| Cabeçalho | Rotas | Obrigatório | Descrição |
|-----------|-------|-------------|-----------|
| `Authorization: Bearer <credencial interna>` | todas | sim | ausente/diferente ⇒ `401 gateway_engine_key_invalid` |
| `X-Gateway-Token: <token do gateway>` | todas, exceto `POST .../access-records` | sim | token externo do cliente, repassado como veio; ausente/inválido/expirado/revogado ⇒ `401 gateway_token_invalid` |
| `X-Gateway-Origin: <IP>` | todas | não | IP de origem do cliente; valor que não seja IP válido é ignorado, nunca registrado |

Estas rotas NÃO aceitam o token do app, e as rotas existentes da API que exigem o token do app (`/v1/conversations/**` e
`/v1/assistant/**`) NÃO aceitam a credencial interna: respondem `401 app_token_invalid`. As demais rotas existentes não têm
autenticação e não são afetadas por esta credencial (research D2, "Limite do isolamento"). Toda chamada do gateway leva
`Host: 127.0.0.1` (guarda de host da API). Nenhum cabeçalho de credencial é registrado em log. Rotas `POST`
recusam qualquer `Origin` (`403 origin_not_allowed`).

**O que estas rotas NÃO oferecem** (e por isso o gateway não pode fazer): listar conversas, apagar, cancelar, qualquer rota de
proposta (confirmar ou recusar), busca, documentos, jobs, projetos, índice, assistente, exportação, token do app. O conjunto
é exatamente o dos títulos `##` abaixo.

## Códigos de erro

Os de `gateway-external-http.md` (mesmos status, códigos e mensagens, pois a API é quem decide) mais:

| Status | `code` | Mensagem (pt) | Quando |
|--------|--------|---------------|--------|
| 401 | `gateway_engine_key_invalid` | "O pedido não veio do gateway." | credencial interna ausente ou diferente |
| 503 | `gateway_not_configured` | "O acesso externo ao chat não está configurado nesta API." | credencial interna ausente, curta ou igual ao token do app |

Cada pedido que chega a uma rota com `X-Gateway-Token` gera registro de acesso com `source = api` (inclusive recusas
reconhecidas); o gateway NÃO reporta de novo o que a API já registrou.

## Representações

As respostas de `POST/GET .../conversations...` usam as mesmas representações da chat-engine (`Conversation`, `Message`,
`Annotations`, `chat-http.md`) SEM filtro: quem filtra para o cliente externo é o gateway (projeção por lista de permissão,
`gateway-external-http.md`). `Conversation.mode` é sempre `read_only`.

## `POST /v1/gateway-engine/conversations`

> **Proposta**

Corpo (`extra="forbid"`): `{"project_id": int, "title": "string"}` (`title` opcional). `project_id` obrigatório e dentro do escopo do
token (`gateway_project_not_allowed` 403 caso contrário). Cria a conversa da chat-engine com `mode = "read_only"` fixo no
código (não há campo `mode` de entrada) e grava a ligação em `gateway_conversations`. `201` com `Conversation`. Aplica a
ordem de decisão do contrato externo (token → limite de requisições → escopo → teto → `unpriced` → limite de gerações). Erros do
store: `not_found` (404) e `project_archived` (409) como em `POST /v1/conversations`.

## `GET /v1/gateway-engine/conversations/{conversation_id}`

> **Proposta**

`200` com `Conversation` se a conversa pertence ao token; senão `404 not_found` (igual a inexistente).

## `GET /v1/gateway-engine/conversations/{conversation_id}/messages`

> **Proposta**

`limit` (1 a 500, padrão 100), `offset` (>= 0). `200 {"messages": [Message]}` (`proposals` sempre vazio). Mesma regra de 404.

## `POST /v1/gateway-engine/conversations/{conversation_id}/messages`

> **Proposta**

Corpo `{"content": "string"}` (validação `parse_content` da chat-engine, 1 a 4000 caracteres). Executa, sob o lock do token,
as checagens de limite/teto/`unpriced`/gerações simultâneas e depois o MESMO caminho de `POST /v1/conversations/{id}/messages`
(conversa, ocupada, projeto arquivado, índice real, disponibilidade do assistente, `ChatEngine.ask`), extraído para função
compartilhada sem mudança de comportamento da rota existente. Responde SSE com os eventos de `chat-http.md`
(`message_started`, `text_delta`, `tool_round`, `message_final`, e quadros `: keep-alive`).

## `POST /v1/gateway-engine/access-records`

> **Proposta**

Relato, pelo gateway, de pedidos que ELE encerrou sem chamar a API. Não exige `X-Gateway-Token`. Corpo:

```json
{"records": [{
  "occurred_at": "ISO-8601",
  "method": "GET | POST | ...",
  "route": "modelo da rota ou unmatched",
  "status": 401,
  "outcome": "token_invalid | route_not_found | origin_not_allowed | origin_blocked | rate_limited | unavailable",
  "origin": "IP | null",
  "occurrences": 1
}]}
```

Validação: `method` e `outcome` de listas fechadas, `route` só modelos conhecidos ou `unmatched`, `occurrences >= 1`, no máximo
um lote limitado (valor definido na implementação, limitado pelo corpo máximo de `BodyGuard`). `204` sem corpo. Registros gravados
com `source = gateway`. O corpo nunca traz token, cabeçalho nem texto de conversa; a API recusa (`422 validation_failed`) campos
desconhecidos (`extra="forbid"`).
