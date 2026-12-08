# Contrato HTTP: canal externo do gateway (chat-gateway)

**[PROPOSTA — a validar na implementação]** Todas as rotas, campos, eventos e códigos deste arquivo são NOVOS e são decisão
desta feature (spec, "Regra de veracidade"); nenhum é afirmado como fato externo. Cada seção ganha a marca
`> **Implementada**` quando o teste de cobertura a conferir (mesma convenção de `docs/specs/chat-engine/contracts/chat-http.md`).
Quem consome este contrato: clientes externos autorizados pelo dono do acervo (navegador não, por padrão — ver "Origem") e,
depois, a `desktop-sharing` (só o que está aqui).

Serviço: `artigo2md.gateway` (serviço `gateway` do compose), só na rede do compose, sem porta publicada no host. Convenções
herdadas (fonte: `docs/specs/chat-engine/contracts/chat-http.md`, texto de abertura): JSON UTF-8 em `snake_case`, datas ISO 8601
com fuso, ids inteiros, erro `{"error": {"code", "message"}}` com mensagem em português, documentação automática desligada
(`/docs`, `/redoc`, `/openapi.json` ⇒ 404). Campo novo opcional em resposta é compatível: o cliente MUST ignorar campos desconhecidos.

Cobertura: o teste de cobertura do gateway compara as rotas registradas no app do gateway com os títulos `##` deste
arquivo no formato `` `MÉTODO /caminho` ``; toda rota registrada precisa estar aqui e vice-versa (FR-026, SC-010). Qualquer
outra rota (escrita, conversão, reprocessamento, gestão, download, proposta, apagar, cancelar, listar conversas) NÃO existe
neste serviço e responde `404 not_found` (FR-002, SC-003).

## Autorização

| Rota | Credencial | Observação |
|------|-----------|------------|
| `GET /health` | nenhuma | saúde do próprio serviço (única exceção, FR-007); não toca a API |
| demais | `Authorization: Bearer <token do gateway>` | exatamente um cabeçalho; formato `a2m_gw_` + 43 caracteres `[A-Za-z0-9_-]`; o token do app do desktop NÃO vale aqui |

Qualquer falha de credencial (ausente, repetida, fora do formato, desconhecida, expirada, revogada, ou o token do app) responde
**o mesmo** `401 gateway_token_invalid`, mesmo corpo e mesma mensagem, sem revelar a causa (Edge Cases, FR-007).

## Origem, `Host` e CORS (research D5)

- `Host`: não é usado nem restringido (o gateway não usa `HostGuard`); só se exige um único cabeçalho bem formado.
- `Origin` presente (pedido de navegador) ⇒ `403 origin_not_allowed`, salvo origem exata listada em
  `ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS` (vazia por padrão). Sem `Origin` (script, `curl`) é aceito.
- Corpo: só `application/json` (415) e até o limite do gateway (413), ambos antes de qualquer outra coisa.

## Códigos de erro (acrescentados; detalhe de status e mensagem)

| Status | `code` | Mensagem (pt) | Quando |
|--------|--------|---------------|--------|
| 401 | `gateway_token_invalid` | "Token inválido ou sem permissão para este acesso." | qualquer falha de credencial acima |
| 403 | `gateway_project_not_allowed` | "O projeto informado não está liberado para este token." | `project_id` fora do escopo do token (exista ou não) |
| 403 | `gateway_cost_cap_reached` | "O teto de custo deste token foi atingido." | custo acumulado calculado >= teto (FR-016) |
| 403 | `gateway_unpriced_limit_reached` | "Este token atingiu o limite de respostas sem custo calculado." | contagem sem custo calculado >= N (FR-017); distinto de `gateway_cost_cap_reached` |
| 429 | `gateway_rate_limited` | "Muitos pedidos em pouco tempo; tente de novo em alguns segundos." | limite de requisições do token ou de recusas da origem (FR-019); cabeçalho `Retry-After` (segundos inteiros) |
| 429 | `gateway_generation_limit` | "Há gerações demais em andamento para este token; aguarde uma terminar." | limite de gerações simultâneas (FR-018); `Retry-After` quando houver estimativa |
| 503 | `gateway_unavailable` | "O serviço de conversa não está disponível agora." | API/banco inalcançável, sem detalhe interno |

Códigos reutilizados (mesmo significado de `chat-http.md`): `invalid_request` (400), `origin_not_allowed` (403), `not_found`
(404; também conversa de outro token), `conversation_busy` (409), `project_archived` (409), `payload_too_large` (413),
`unsupported_media_type` (415), `validation_failed` (422), `assistant_unavailable` (503, com a razão em português da
disponibilidade; nada foi enviado a provedor algum — FR-004 da chat-engine), `internal_error` (500).

Ordem de decisão num pedido (a primeira que falhar responde): forma do pedido (`Origin`, `Content-Type`, tamanho) → rota
existente → limite de recusas da origem → formato do token → token válido, não revogado e não expirado → limite de
requisições do token → corpo e parâmetros → escopo/propriedade da conversa → teto de custo → limite sem custo calculado →
limite de gerações → ocupada/arquivado/índice/disponibilidade → geração.

## Representações (projeção por lista de permissão; campos não listados nunca saem)

### `Conversation`

```json
{
  "id": 1,
  "project_id": 3,
  "project_name": "string",
  "title": "string",
  "mode": "read_only",
  "created_at": "ISO-8601",
  "updated_at": "ISO-8601",
  "generating": false
}
```

`mode` é sempre `read_only` e imutável (FR-006). Descartados em relação à `chat-engine`: `cost` (gasto do dono).

### `Message`

```json
{
  "id": 10,
  "conversation_id": 1,
  "role": "user | assistant",
  "content": "string",
  "status": "generating | completed | interrupted | error | incomplete",
  "status_reason": "string | null",
  "error": {"code": "string", "message": "string"},
  "annotations": Annotations,
  "notices": [{"code": "string", "message": "string"}],
  "created_at": "ISO-8601",
  "finished_at": "ISO-8601 | null"
}
```

Semântica de `content`, `status`, `status_reason`, `error`, `notices` idêntica à de `chat-http.md` (`Message`). Descartados:
`provider`, `model`, `usage`, `cost`, `proposals`. **`content` e `passage.text` são texto de modelo/documento NÃO confiável**: o
cliente MUST exibi-los sem executar HTML nem script e MUST NOT carregar recurso remoto citado neles (imagem, link
pré-carregado, iframe). O cliente MUST NOT apresentar `status = verified` como fato confirmado nem os numerais de
`numbers[]` como conferidos (`chat-http.md`, "Obrigações do consumidor").

### `Annotations`

Mesma forma de `chat-http.md` (`citations`, `numbers`, `rejected_citations`, `unverified_numbers`), com `passage` reduzido a:

```json
{
  "ref": 3,
  "project_name": "string",
  "document_name": "string",
  "page_kind": "page | range | unknown",
  "page_start": 4,
  "page_end": 4,
  "text": "string",
  "outdated": false,
  "document_absent": false,
  "document_state": "current | changed | absent | deleted"
}
```

`page_start`/`page_end` nulos com `page_kind = unknown`: exibir "página desconhecida" (FR-003). Descartados: `project_id`,
`document_id`. Nenhum campo de caminho, URL de download ou Markdown completo existe nesta representação (SC-003).

## `GET /health`

> **Proposta**

`200 {"status": "ok", "service": "artigo2md-gateway", "version": "<versão do pacote>"}`. Sem credencial, não toca a API nem o banco.

## `POST /v1/conversations`

> **Proposta**

Cria uma conversa `read_only` sobre um projeto do escopo do token. Corpo (`extra="forbid"`):

```json
{"project_id": 3, "title": "string"}
```

- `project_id`: inteiro positivo, **obrigatório** (sem escopo "todos os projetos", P1). Ausente/nulo ⇒ 422 `validation_failed`.
- `title`: opcional, 1 a 200 caracteres após remover espaços das pontas (regra de `chat_conversations_title_check`).
- Qualquer outro campo, inclusive `mode`, ⇒ 400 `invalid_request` (o cliente não escolhe o modo, FR-006).
- `201` com `Conversation`. Erros: `gateway_project_not_allowed` (403), `not_found` (404, projeto inexistente não é revelado: o
  gateway só responde 403 para qualquer projeto fora do escopo), `project_archived` (409), `gateway_token_invalid` (401), `gateway_*`
  de limite/teto (403/429), `gateway_unavailable` (503).

## `GET /v1/conversations/{conversation_id}`

> **Proposta**

`200` com `Conversation` da conversa criada por este token. Conversa de outro token, do app ou inexistente ⇒ `404 not_found`
indistinguíveis (FR-011).

## `GET /v1/conversations/{conversation_id}/messages`

> **Proposta**

Parâmetros: `limit` (1 a 500, padrão 100) e `offset` (>= 0) — valores de `conversations.py:39-41`. `200 {"messages": [Message]}` na ordem da
conversa. Mesma regra de 404 da rota anterior.

## `POST /v1/conversations/{conversation_id}/messages`

> **Proposta**

Envia a pergunta e responde em streaming SSE (`Content-Type: text/event-stream`). Corpo: `{"content": "string"}` (`extra="forbid"`;
1 a 4000 caracteres após remover espaços das pontas, sem NUL nem caractere de controle além de tabulação e quebra de linha —
mesma validação da chat-engine, aplicada antes de qualquer provedor; a recusa cita só o NOME do campo).

Eventos (cada quadro `event: <nome>` + `data: <JSON numa linha>`; comentário `: keep-alive` a cada 15 s):

| Evento | `data` |
|--------|--------|
| `message_started` | `{"conversation_id", "user_message_id", "message_id"}` |
| `text_delta` | `{"message_id", "text"}` |
| `tool_round` | `{"message_id", "round"}` (indicação de progresso; sem nomes de ferramenta) |
| `message_final` | `{"message": Message}` (resposta gravada, com `annotations` conferidas) |

Eventos que a API possa emitir e não constam acima (por exemplo `proposal_created`) são descartados pelo gateway e contados
sem conteúdo; nenhuma proposta é oferecida, listada nem confirmável por este canal (FR-006). O fluxo termina em `message_final`.
Desconexão do cliente cancela a geração (a mensagem fica `interrupted`); não há rota de cancelamento (P6). Revogação do token
durante a geração encerra a geração do mesmo modo e o último quadro traz `status = interrupted`.

Recusas antes do fluxo (status HTTP normal, sem SSE): as da "Ordem de decisão", mais `conversation_busy` (409) quando a conversa já
gera, `project_archived`, `assistant_unavailable` e `validation_failed`.

## Registro de acesso

Cada pedido recebido, aceito ou recusado, gera registro (FR-020) com campos e valores de `outcome` da lista fechada de
`data-model.md` (AccessRecord). Nenhum registro nem log contém token, pergunta, resposta ou trecho (FR-021).
