# Contrato HTTP: rotas `/v1/assistant` da API local

**[VALIDADO — implementado e testado na `llm-providers`; mudanças entram pela spec da feature consumidora (CHK027, decisão do operador em 2026-12-03)]** Rotas novas desta feature na API da stack (`src/artigo2md/api/routes/
assistant.py`). Convenções herdadas de `docs/specs/project-api/contracts/http-api.md`: payload em snake_case, erro
`{"error": {"code", "message"}}` com mensagem em português, `HostGuard`/`OriginGuard`/`BodyGuard` de
`api/security.py`, documentação automática desligada.

## Autorização

| Rota | Token do app (`Authorization: Bearer <ARTIGO2MD_API_APP_TOKEN>`) | Cabeçalho `Origin` |
|------|-------------------------------------------------------------------|--------------------|
| `PUT`/`DELETE /v1/assistant/credential` | obrigatório | recusado sempre (403 `origin_not_allowed`) |
| `PUT /v1/assistant/notice-acceptance` | obrigatório | recusado sempre |
| `PUT /v1/assistant/settings` | obrigatório | recusado sempre |
| `GET` desta lista | obrigatório | regra geral de `OriginGuard` |

Token ausente ou diferente: 401 `app_token_invalid` ("O pedido não veio do app do artigo2md."). Token não configurado
na API (variável vazia): toda rota de `/v1/assistant` responde 503 `assistant_not_configured`, e o resto da API segue
normal (FR-024). O valor do token nunca aparece em resposta nem em log. `CORS_REQUEST_HEADERS` não ganha
`Authorization`: navegador não chama estas rotas.

Códigos de erro novos em `api/errors.py`: `app_token_invalid` (401), `assistant_not_configured` (503),
`credential_invalid` (422, chave vazia, longa demais ou com caractere de controle).

## `PUT /v1/assistant/credential`

Entrega a chave (FR-028). Corpo: `{"api_key": "<chave>"}` (`extra="forbid"`). A API remove espaços e quebras de linha
das pontas, recusa vazia, maior que 512 bytes ou com caractere de controle (422 `credential_invalid`).

`200`: `{"present": true, "suffix": "<4 últimos>", "delivered_at": "<ISO 8601>"}`. A chave nunca volta.

## `DELETE /v1/assistant/credential`

Descarta a chave da memória. `200`: `{"present": false, "suffix": null, "delivered_at": null}`. Idempotente.

## `GET /v1/assistant/credential`

`200`: mesmo formato do `PUT`; sem chave, `present: false`.

## `GET /v1/assistant/notice`

`200`: `{"version": <int>, "leaves_machine": [<str>], "stays_local": [<str>], "accepted": <bool>,
"accepted_at": <ISO | null>}`. Erro de leitura do banco: `accepted: false` (FR-006).

## `PUT /v1/assistant/notice-acceptance`

Corpo: `{"version": <int>}`. Versão diferente da atual: 409 `invalid_transition`. `200`: mesmo corpo do `GET
/v1/assistant/notice`. Banco fora: 503 `database_unavailable` (código existente).

## `GET /v1/assistant/settings` e `PUT /v1/assistant/settings`

Corpo/resposta: `{"provider": "anthropic" | "ollama", "remote_model": "<id>", "local_model": "<nome> | null"}`.
`remote_model` fora da tabela de preços é aceito, com o custo futuro "desconhecido" (FR-013, FR-017). `200` devolve o
estado gravado. `provider` fora da lista, `remote_model`/`local_model` fora de `^[A-Za-z0-9._:-]{1,128}$` ou campo
extra: 400 `invalid_request` (validação de entrada do FastAPI, como no resto da API). `local_model` é opcional e vira
`null` quando omitido.

## `GET /v1/assistant/availability`

`200`: `{"provider", "state": "ready" | "unavailable", "missing": [<código>], "message": "<pt>",
"remote": {"credential_present", "notice_accepted"}, "local": {"reachable", "model_present"}}`. `local.*` é `null`
quando o provedor escolhido é o remoto (a sonda do Ollama só roda com o provedor local escolhido). Os códigos de
`missing` estão em `data-model.md` (Availability). Nunca 5xx por falta de chave ou de Ollama: indisponível é estado,
não erro (FR-024).

## `GET /v1/assistant/local-provider`

Sonda feita de dentro do container (research D7), tempo-limite total 4 s. `200`: `{"reachable": <bool>,
"version": "<str> | null", "models": [{"name", "tools": "supported" | "unsupported" | "unknown",
"streaming": "supported"}], "checked_at": "<ISO>"}`. A sonda só lista nomes (`/api/tags`): `tools` sai
`"unknown"` para todos os modelos; o suporte de cada modelo é lido de `/api/show` por `capabilities` quando ele é
escolhido. Sonda sem resposta em 4 s ou com formato inesperado: `200` com `reachable: false` (nunca erro).

## Fora deste contrato

Não há rota de geração nesta feature: a geração é a interface Python de `contracts/llm-interface.md`, consumida pela
futura `chat-engine` dentro da própria API.
