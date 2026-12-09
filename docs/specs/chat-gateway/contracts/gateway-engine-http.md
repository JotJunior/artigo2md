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

Os de `gateway-external-http.md` (mesmos status, códigos e mensagens, pois a API é quem decide) mais os dois abaixo. **Estes dois
e os códigos de infraestrutura (`database_unavailable`, `internal_error`) são só internos**: o gateway nunca os repassa ao cliente
externo; todos viram `503 gateway_unavailable` (mapeamento em `gateway-external-http.md`, "Códigos de erro vindos da API"):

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

> **Implementada** (chat-gateway, tarefa 4.3)

Corpo (`extra="forbid"`): `{"project_id": int, "title": "string"}` (`title` opcional). `project_id` obrigatório e dentro do escopo do
token (`gateway_project_not_allowed` 403 caso contrário). Cria a conversa da chat-engine com `mode = "read_only"` fixo no
código (não há campo `mode` de entrada) e grava a ligação em `gateway_conversations`. `201` com `Conversation`. Aplica a
ordem de decisão do contrato externo, etapas E4 a E8 e `project_archived` de E12 (token → limite de requisições → corpo →
escopo → arquivado). **Não** aplica teto de custo, limite sem custo calculado nem limite de gerações (tarefa 1.1, CHK049: só
`POST .../messages` os aplica). Erros do store: `project_archived` (409) como em `POST /v1/conversations`; `not_found` (404) do
projeto, se o projeto sumir após a checagem de escopo, é devolvido como `403 gateway_project_not_allowed`; o contrato externo
não tem `404` nesta rota.

## `GET /v1/gateway-engine/conversations/{conversation_id}`

> **Implementada** (chat-gateway, tarefa 4.3)

`200` com `Conversation` se a conversa pertence ao token; senão `404 not_found` (igual a inexistente). Sem teto nem limites de geração (E9 a E11 não se aplicam).

## `GET /v1/gateway-engine/conversations/{conversation_id}/messages`

> **Implementada** (chat-gateway, tarefa 4.3)

`limit` (1 a 500, padrão 100), `offset` (>= 0). `200 {"messages": [Message]}` (`proposals` sempre vazio). Mesma regra de 404 e mesma isenção de E9 a E11.

## `POST /v1/gateway-engine/conversations/{conversation_id}/messages`

> **Implementada** (chat-gateway, tarefa 4.4)

Corpo `{"content": "string"}` (validação `parse_content` da chat-engine, 1 a 4000 caracteres). Executa (etapas E6 a E12 do contrato externo), sob o lock do token,
as checagens de limite/teto/`unpriced`/gerações simultâneas e depois o MESMO caminho de `POST /v1/conversations/{id}/messages`
(conversa, ocupada, projeto arquivado, índice real, disponibilidade do assistente, `ChatEngine.ask`), extraído para função
compartilhada sem mudança de comportamento da rota existente. Responde SSE com os eventos de `chat-http.md`
(`message_started`, `text_delta`, `tool_round`, `message_final`, e quadros `: keep-alive`).

## `POST /v1/gateway-engine/access-records`

> **Implementada** (chat-gateway, tarefa 4.5)

Relato, pelo gateway, de pedidos que ELE encerrou sem chamar a API. Não exige `X-Gateway-Token`. Corpo:

```json
{"records": [{
  "occurred_at": "ISO-8601",
  "method": "GET | POST | PUT | PATCH | DELETE | HEAD | OPTIONS | OTHER",
  "route": "modelo da rota ou unmatched",
  "status": 401,
  "outcome": "token_invalid | route_not_found | origin_not_allowed | origin_blocked | invalid_request | validation_failed | payload_too_large | unsupported_media_type | unavailable | internal_error",
  "origin": "IP | null",
  "occurrences": 1
}]}
```

Os `outcome` relatáveis são só os que o GATEWAY encerra sozinho (os da API não passam por aqui; lista completa e quem grava cada um em `data-model.md`, AccessRecord): `token_invalid` (ausente, repetido ou fora do formato), `route_not_found` (404 de rota ou método inexistente), `origin_not_allowed` (`Origin`), `origin_blocked` (limite de origem, agregado), `invalid_request` (`Host` malformado ou duplicado, e o 400 de corpo, caminho ou paginação que ele recusa antes da API), `validation_failed` (422 de valor fora da faixa ou campo obrigatório ausente, que ele decide sozinho antes da API), `payload_too_large` (413), `unsupported_media_type` (415), `unavailable` (API inalcançável ou código interno mapeado) e `internal_error` (500 do gateway). `GET /health` NÃO é relatado. Validação: `method` e `outcome` de listas fechadas, `route` só modelos conhecidos ou `unmatched`, `occurrences >= 1`, no máximo
**100 registros por lote** (`ARTIGO2MD_GATEWAY_REPORT_BATCH_SIZE`; [PROPOSTA — a aceitar]; derivado: cada registro serializado tem menos de 512 bytes, 100 × 512 = 51 200 bytes, abaixo dos 64 KiB do corpo do gateway; lote maior ⇒ `422 validation_failed`). `204` sem corpo. Registros gravados
com `source = gateway`. O corpo nunca traz token, cabeçalho nem texto de conversa; a API recusa campos desconhecidos
(`extra="forbid"`) com `400 invalid_request` e valores fora das listas ou faixas com `422 validation_failed` (regra única da
tarefa 1.1, CHK050; igual a `chat-http.md`).
