# Contrato HTTP: rotas `/v1/conversations` da API local (chat-engine)

**[Implementada nas tarefas 6.2 a 6.5; seções marcadas e conferidas por `tests/test_api_chat_contract.py`]** Rotas novas desta feature na API da stack (`src/artigo2md/api/routes/
conversations.py`, novo). Nomes de rotas, campos, eventos e códigos novos são decisão desta feature (spec, "Regra de
veracidade"); viram contrato validado quando cada seção ganhar a marca `> **Implementada**` (mesma convenção de
`docs/specs/document-index/contracts/http-index.md`).

Convenções herdadas, sem mudança (fonte: `docs/specs/project-api/contracts/http-api.md`, "Regras gerais"; e
`docs/specs/llm-providers/contracts/assistant-http.md`): JSON UTF-8 em `snake_case`, datas ISO 8601 com fuso, ids
inteiros, erro `{"error": {"code", "message"}}` com mensagem em português (FR-036), `HostGuard`/`OriginGuard`/
`BodyGuard` de `src/artigo2md/api/security.py` (corpo só `application/json`, até 16 MiB), documentação automática
desligada. Campo novo opcional em resposta é compatível: o cliente MUST ignorar campos desconhecidos.

Cobertura: `tests/test_api_contract_coverage.py` passa a ler este arquivo; as rotas aparecem nos títulos `##` no
formato `` `MÉTODO /v1/...` `` (mesma forma reconhecida para `assistant-http.md`, `ASSISTANT_HEADING`/
`ASSISTANT_ROUTE`) e toda rota registrada precisa estar aqui e vice-versa (FR-035, SC-009).

## Autorização

| Rota | Token do app (`Authorization: Bearer <ARTIGO2MD_API_APP_TOKEN>`) | Cabeçalho `Origin` |
|------|-------------------------------------------------------------------|--------------------|
| `GET` desta lista | obrigatório | regra geral de `OriginGuard` |
| `POST` e `DELETE` desta lista | obrigatório | recusado sempre (403 `origin_not_allowed`) |

Mesmas dependências das rotas do assistente (`require_assistant_read`, `require_assistant_write`): token ausente ou
diferente → 401 `app_token_invalid`; token não configurado na API → 503 `assistant_not_configured` (FR-027). O token
nunca aparece em resposta nem em log.

A pergunta (`POST .../messages`) e a confirmação de proposta também conferem a marca do índice
(`require_real_index`, `src/artigo2md/api/deps.py`): banco de teste → 503 `index_test_scope`.

## Códigos de erro novos (acrescentados a `ERRORS` em `api/errors.py`)

| Status | `code` | Mensagem padrão (pt) | Quando |
|--------|--------|----------------------|--------|
| 409 | `conversation_busy` | "Esta conversa já está gerando uma resposta. Aguarde ou cancele antes de perguntar de novo." | segunda pergunta durante uma geração (FR-007); `DELETE` de conversa com geração ativa |
| 503 | `assistant_unavailable` | "O assistente não está disponível agora." (a rota troca pela `message` da disponibilidade) | disponibilidade `unavailable` ou modelo local sem ferramentas (FR-004) |

Códigos existentes reutilizados: `invalid_request` (400), `app_token_invalid` (401), `origin_not_allowed` (403),
`not_found` (404), `invalid_transition` (409), `project_archived` (409), `validation_failed` (422),
`database_unavailable` (503), `index_test_scope` (503), `assistant_not_configured` (503), `internal_error` (500).

## Representações

### `Conversation`

```json
{
  "id": 1,
  "project_id": "int | null",
  "project_name": "string | null",
  "title": "string",
  "mode": "full | read_only",
  "gateway_token_id": "int | null",
  "created_at": "ISO-8601",
  "updated_at": "ISO-8601",
  "generating": false,
  "cost": {
    "computed_usd": "decimal em texto",
    "computed_messages": 0,
    "local_zero_messages": 0,
    "unknown_messages": 0,
    "unavailable_messages": 0
  }
}
```

- `project_id`/`project_name` nulos = escopo "todos os projetos" (só projetos ativos, FR-009).
- `cost.computed_usd` soma só as mensagens `computed`; os demais estados são contados à parte e nunca somados como zero
  (FR-020, SC-007). `"0"` quando não há mensagem `computed`.
- `generating`: há geração ativa agora nesta API.
- `mode`: fixado na criação da conversa e imutável; nenhuma rota o altera (FR-026).
- `gateway_token_id`: **emenda aditiva da feature `chat-gateway`** (tarefa 1.8/4.2.2, decisão 043). Identificador do token do
  gateway que criou a conversa, derivado por junção com `gateway_conversations`; `null` = conversa do próprio app. Só leitura:
  nenhuma rota de entrada o aceita. Campo novo e opcional para o cliente: quem o ignora segue igual (compatível). Rótulo, aviso
  e filtro de tela das conversas externas ficam com a `desktop-sharing`.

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
  "provider": "anthropic | ollama | null",
  "model": "string | null",
  "usage": [{"completeness": "complete | partial | absent", "input_tokens": 0, "output_tokens": 0}],
  "cost": {"status": "computed | unknown | unavailable | local_zero", "amount_usd": "string | null", "calls": [MessageCost]},
  "annotations": Annotations,
  "notices": [{"code": "string", "message": "string"}],
  "proposals": [ActionProposal],
  "created_at": "ISO-8601",
  "finished_at": "ISO-8601 | null"
}
```

- `error` é `null` em `completed` e `interrupted`; em `error` e `incomplete` traz `code` (igual a `status_reason`: o do
  `LLMError` em `error`, `max_tokens`, `refusal`, `tool_round_limit`, `empty_response` ou `internal_error` etc.) e
  `message` em português (FR-032). Uma resposta cortada pelo limite de rodadas é `incomplete`, não `error`.
- `usage[]` e `cost.calls[]` têm um item por chamada ao provedor; os campos de cada item são os de `TokenUsage` e
  `MessageCost` da `llm-providers` (`docs/specs/llm-providers/data-model.md`), serializados com os mesmos nomes.
- `role = user`: `provider`, `model`, `usage`, `cost`, `annotations` nulos e `proposals` vazio. Resposta ainda `generating`:
  `usage` vazio, `cost` e `annotations` nulos (a conferência e o custo só existem no estado final).
- **`content` de `role = assistant` (e cada `text_delta`) é texto gerado pelo modelo sob influência de conteúdo não
  confiável** (trechos com instruções plantadas, LLM01/LLM05): o cliente MUST exibi-lo sem executar HTML nem script e
  MUST NOT carregar recurso remoto citado nele (imagem, link pré-carregado, iframe), mesma regra de `passage.text`.
  Carregar uma imagem remota montada pelo modelo enviaria conteúdo do acervo para fora da máquina (Princípio I).

### `Annotations` (resultado da conferência, FR-005, FR-016, FR-018)

```json
{
  "citations": [{
    "ref": 3,
    "start": 120, "end": 127,
    "status": "verified | unverified",
    "passage": {
      "ref": 3, "project_id": 1, "project_name": "string",
      "document_id": 7, "document_name": "string",
      "page_kind": "page | range | unknown", "page_start": 4, "page_end": 4,
      "text": "string",
      "outdated": false, "document_absent": false,
      "document_state": "current | changed | absent | deleted"
    }
  }],
  "numbers": [{"start": 200, "end": 202, "text": "42", "status": "unverified | passage_text_only"}],
  "rejected_citations": 0,
  "unverified_numbers": 0
}
```

- `start`/`end`: posição em code points no `content` da mensagem (o texto não muda; o cliente aplica a anotação na
  exibição).
- `status = verified` significa só que a `ref` aponta para um trecho **recuperado na conversa** (FR-016); não afirma
  que o trecho sustenta a frase. O cliente MUST mostrar o trecho citado ao lado, para o usuário conferir, e MUST NOT
  apresentar `verified` como "fato confirmado" (ASI09/LLM09).
- `citations[].passage` é `null` quando `status = unverified` (a `ref` não existe na conversa). `page_start`/`page_end`
  nulos com `page_kind = unknown`: exibir "página desconhecida" (FR-017).
- `numbers[]` só lista os numerais **não** conferidos (regra da research, Decision 4): `unverified` = o numeral não está
  na base de verificação nem em texto de trecho; `passage_text_only` = aparece só em texto de trecho recuperado
  (conteúdo não confiável), que não verifica número sobre o acervo (FR-018). Nenhum dos dois é "conferido"; o cliente MUST
  NOT apresentá-los como confirmados. `unverified_numbers` conta os dois.
- `passage.text` é **conteúdo não confiável do documento** (mesma regra de `http-index.md` para `text`): o cliente
  MUST exibi-lo sem executar HTML nem script e sem carregar recurso remoto.

### `ActionProposal`

```json
{
  "id": 5,
  "conversation_id": 1,
  "message_id": 11,
  "kind": "convert | reprocess",
  "document_id": 7,
  "document_name": "string",
  "project_id": 1,
  "engine": "auto | docling | pymupdf | mineru | markitdown",
  "reason": "string",
  "status": "pending | confirmed | declined | failed",
  "failure": {"code": "string", "message": "string"},
  "job": Job,
  "created_at": "ISO-8601",
  "decided_at": "ISO-8601 | null"
}
```

- `job` é a representação `Job` de `http-api.md` (lida de `jobs` na hora), `null` sem job; `failure` é `null` fora de
  `status = failed`.
- `reason` é texto do modelo: conteúdo não confiável para tela, como `passage.text`.

### Avisos (`notices[].code`)

| `code` | Quando |
|--------|--------|
| `history_trimmed` | o histórico enviado foi recortado (FR-030) |
| `partial_coverage` | alguma busca da resposta teve `coverage.indexed < coverage.eligible` (FR-019) |
| `empty_index` | alguma busca da resposta teve `coverage.indexed = 0` |
| `search_failed` | alguma ferramenta falhou (`search_unavailable`, `search_busy`, `project_archived`, banco) |
| `tool_result_truncated` | algum resultado foi cortado no teto (FR-031) |
| `citations_rejected` | `rejected_citations > 0` (FR-016) |
| `numbers_unverified` | `unverified_numbers > 0` (FR-018) |
| `api_restarted` | a API reiniciou durante a geração (research, Decision 15) |

`message` de cada aviso em português; os avisos são postos pelo servidor, independentes do que o modelo escreveu.

## `POST /v1/conversations`

> **Implementada** (chat-engine, tarefa 6.2).

Cria a conversa (FR-001). Corpo (`extra="forbid"`; ausente equivale a `{}`, ou seja, todos os projetos, título padrão e
`full`):

```json
{"project_id": 1, "title": "string", "mode": "full"}
```

- `project_id`: inteiro positivo ou `null`/omitido (= todos os projetos).
- `title`: opcional, 1 a 200 caracteres após remover espaços das pontas `[PROPOSTA — a validar na implementação]`.
- `mode`: opcional, `full` (padrão) ou `read_only` (FR-026). O modo é **imutável**: fixado aqui, nenhuma rota o altera
  (a `chat-gateway` depende de `read_only` persistente; alterá-lo reabriria a confirmação de propostas).

`201`: `Conversation`. Erros: 400 `invalid_request` (formato), 404 `not_found` (projeto), 409 `project_archived`,
422 `validation_failed` (`title` vazio ou longo, `mode` fora da lista), 503 `database_unavailable`.

## `GET /v1/conversations`

> **Implementada** (chat-engine, tarefa 6.2).

Querystring: `project_id` (opcional; filtra conversas daquele projeto), `limit` 1..500 (padrão 100) e `offset` >= 0
(padrão 0), mesma faixa do histórico em `http-api.md`. Sem `project_id`, lista todas (de projeto e de "todos").

`200`: `{"conversations": [Conversation]}` por `updated_at` decrescente, depois `id` decrescente. Conversas de projeto
arquivado aparecem (FR-033). Erros: 400, 503 `database_unavailable`.

## `GET /v1/conversations/{conversation_id}`

> **Implementada** (chat-engine, tarefa 6.2).

`200`: `Conversation`. Erros: 404, 503 `database_unavailable`.

## `GET /v1/conversations/{conversation_id}/messages`

> **Implementada** (chat-engine, tarefa 6.2).

Querystring `limit` 1..500 (padrão 100) e `offset` >= 0, por `id` crescente (ordem da conversa, SC-005).

`200`: `{"messages": [Message]}`. Uma mensagem `generating` aparece com o texto já gravado (vazio até o fim) e
`status = generating`. Erros: 400, 404, 503.

## `DELETE /v1/conversations/{conversation_id}`

> **Implementada** (chat-engine, tarefa 6.2).

Apaga a conversa com mensagens, trechos, citações, chamadas de ferramenta e propostas (cascata; US2, cenário 4).
Jobs já criados por propostas confirmadas não são tocados. `204`. Erros: 404, 409 `conversation_busy` (geração ativa:
cancele antes), 503.

## `POST /v1/conversations/{conversation_id}/messages`

> **Implementada** (chat-engine, tarefa 6.3).

Faz uma pergunta e recebe a resposta em streaming (FR-004 a FR-007). Corpo (`extra="forbid"`):

```json
{"content": "string"}
```

Validação **antes** de qualquer chamada ao provedor, nesta ordem (todas em JSON, antes de abrir o fluxo):

1. formato do corpo → 400 `invalid_request`;
2. `content`: 1 a 4000 caracteres após remover espaços das pontas `[PROPOSTA — a validar na implementação]`, sem
   NUL, sem substituto isolado e sem caractere de controle além de tabulação e quebra de linha (`\n` e `\r`, para
   aceitar texto colado do Windows) → 422 `validation_failed` citando só o nome do campo (FR-031);
3. conversa inexistente → 404 `not_found`;
4. geração ativa na conversa → 409 `conversation_busy` (FR-007);
5. projeto da conversa arquivado → 409 `project_archived` (FR-033);
6. marca do índice de teste → 503 `index_test_scope`;
7. disponibilidade (`compute_availability`, `src/artigo2md/llm/availability.py`) não pronta, ou modelo local com
   `ModelCapabilities.tools = unsupported` → 503 `assistant_unavailable` com a `message` da disponibilidade ou de
   `tools_not_supported`; nada é enviado a provedor algum (FR-004).

A rota fecha o provedor aberto para a pergunta quando a geração termina (também no cancelamento e na desconexão).

Passou: a pergunta é gravada (`role = user`), a resposta nasce `generating` e a rota responde:

**`200`**, `Content-Type: text/event-stream`, `Cache-Control: no-cache`, `X-Accel-Buffering: no` (mesmos cabeçalhos
de `routes/events.py`). Cada evento tem `event:` e uma linha `data:` com JSON numa linha; comentário `: keep-alive` a
cada 15 s; sem `id:`.

| `event` | `data` | Quando |
|---------|--------|--------|
| `message_started` | `{"conversation_id": int, "user_message_id": int, "message_id": int, "provider": str, "model": str}` | primeiro evento, sempre |
| `text_delta` | `{"message_id": int, "text": str}` | cada pedaço de texto do provedor, na ordem recebida (FR-005) |
| `tool_round` | `{"message_id": int, "round": int, "calls": [{"name": str, "outcome": str}]}` | depois de executar as ferramentas de uma rodada; sem argumentos nem resultados |
| `proposal_created` | `{"proposal": ActionProposal}` | proposta gravada como `pending` (nunca em `read_only`) |
| `message_final` | `{"message": Message}` | **último evento, exatamente um**, depois da gravação final: `status`, `annotations`, `notices`, `cost`, `error` |

- O texto final gravado é a concatenação dos `text_delta` transmitidos (FR-005); a conferência chega só em
  `message_final.message.annotations` e nunca reescreve texto já enviado.
- Falha do provedor no meio (`LLMError`), limite de rodadas ou cancelamento terminam em `message_final` com o
  `status` correspondente (research, Decision 16). Nenhum erro depois de abrir o fluxo vira status HTTP.
- Desconexão do cliente: a geração é cancelada e gravada `interrupted` (FR-006); não há `message_final` para quem
  desconectou.
- Os quadros só levam dados da própria conversa; trechos e argumentos de ferramenta não passam pelo fluxo.

## `POST /v1/conversations/{conversation_id}/cancel`

> **Implementada** (chat-engine, tarefa 6.4).

Cancela a geração ativa da conversa (FR-006). Sem corpo. Idempotente.

`200`: `{"cancelled": true, "message_id": 12}` quando havia geração; `{"cancelled": false, "message_id": null}`
quando não havia. A resposta cancelada termina `interrupted` com `status_reason = "cancelled"`. Erros: 404, 503.

## `POST /v1/conversations/{conversation_id}/proposals/{proposal_id}/confirm`

> **Implementada** (chat-engine, tarefa 6.4).

Executa a proposta (FR-023, FR-024, FR-029). Sem corpo. Única forma de executar uma proposta.

1. proposta inexistente ou de outra conversa → 404;
2. conversa `read_only` → 409 `invalid_transition` (FR-026);
3. `declined`/`failed` → 409 `invalid_transition`;
4. `confirmed` → `200` com a mesma proposta e o mesmo `job` (idempotente, nenhum job novo);
5. `pending` → revalida documento, escopo e projeto ativo e cria o job pelas regras de `POST
   /v1/documents/{document_id}/jobs` (`http-api.md`, "Jobs"), na mesma transação que marca `confirmed`.
   Revalidação recusada ou `active_job_exists` → a proposta vai a `failed` com `failure` em português e a resposta é
   `200` com a proposta (o pedido foi processado; o resultado está na proposta).

`200`: `ActionProposal`. A fila fora do ar depois da criação do job segue o fluxo manual: o `job` volta com `status =
failed` e `error_summary` em português; a proposta fica `confirmed` (o job existe). Erros: 404, 409, 503
`database_unavailable`, 503 `index_test_scope`.

## `POST /v1/conversations/{conversation_id}/proposals/{proposal_id}/decline`

> **Implementada** (chat-engine, tarefa 6.4).

Recusa a proposta (FR-025). Sem corpo. `pending` → `declined`; `declined` → `200` igual (idempotente); `confirmed`/
`failed` → 409 `invalid_transition`. `200`: `ActionProposal`. Erros: 404, 409, 503.

## Obrigações do consumidor

Resumo do que as rotas acima exigem de quem as consome (`desktop-chat`, `chat-gateway`); cada linha cita onde a regra
nasce e onde está detalhada neste contrato. Nenhuma obrigação nova nasce aqui: a tabela só reúne o que a spec, o plan e as decisões
do dono do produto (tarefa 9.2) já registram.

| Obrigação do consumidor | Origem | Detalhe neste contrato |
|-------------------------|--------|------------------------|
| Exibir `Message.content`, `text_delta`, `passage.text` e `reason` sem executar HTML nem script e sem carregar recurso remoto citado neles (imagem, link pré-carregado, iframe) | plan.md, CE-SEC-07 (LLM01/LLM05, Princípio I) | `Message`, `Annotations` e `ActionProposal` |
| Não apresentar `status = verified` como "fato confirmado" e mostrar o trecho citado ao lado, para o usuário conferir; não apresentar os numerais de `numbers[]` como conferidos | plan.md, CE-SEC-09 (ASI09/LLM09); spec.md, FR-016 e FR-018 | `Annotations` |
| A `chat-gateway` MUST NOT usar o token do app do desktop: credencial própria, restrita a conversas `read_only` (com o token do app ela teria o poder de confirmar propostas de conversas `full`) | plan.md, CE-SEC-10 (ASI03); spec.md, FR-026 | `POST /v1/conversations` (`mode` imutável) e `POST .../proposals/{proposal_id}/confirm` |
| Ignorar campos desconhecidos nas respostas | convenção herdada de `http-api.md` | texto de abertura |
| `desktop-chat`: oferecer ao usuário apagar conversas (`DELETE /v1/conversations/{id}`); retenção, tamanho e criptografia em repouso de `chat_*` ficam fora de escopo | decisão `dec-063` (security CHK019) | `DELETE /v1/conversations/{conversation_id}` |
| `desktop-chat`: mostrar o custo acumulado da conversa (`Conversation.cost`), sem somar `unknown`, `unavailable` nem `local_zero` como valor; a API não impõe teto de custo nem de gerações simultâneas entre conversas | decisão `dec-064` (security CHK020); spec.md, FR-020 | `Conversation.cost` |
| `desktop-chat`: mostrar o evento `tool_round` como indicação de progresso enquanto a resposta está em ferramentas, com critério de aceite na spec dela | decisão `dec-065` (ux CHK010) | evento `tool_round` |
| `desktop-chat`: a spec dela MUST ter critérios de aceite para "mostrar o trecho citado ao lado" e "não apresentar `verified` como fato confirmado" | decisão `dec-066` (ux CHK015) | `Annotations` |
| `chat-gateway`: teto de custo por token e limite de requisições são dela (a API não os impõe) | decisão `dec-064`; `docs/roadmap.md`, item 15 | fora deste contrato |

**Decisões do dono do produto sobre os itens `{humano}` dos checklists** (tarefa 9.2 de `tasks.md`; todas escolheram a
opção recomendada pelo agente):

- **CHK012 (`checklists/api.md`)**: as metas de SC-006 viram requisito fechado, com teste de regressão nesta feature
  (`dec-061`; tarefas 10.1 e 10.2).
- **CHK005 (`checklists/security.md`)**: a credencial própria da `chat-gateway` (restrita a conversas `read_only`, sem o
  token do app) é obrigação da feature `chat-gateway`, registrada em `docs/roadmap.md`, item 15; nada a implementar aqui
  (`dec-062`).
- **CHK019 (`checklists/security.md`)**: retenção, limite de tamanho e criptografia em repouso de `chat_*` ficam fora de
  escopo; a `desktop-chat` tem a obrigação de oferecer apagar conversas (`dec-063`).
- **CHK020 (`checklists/security.md`)**: sem teto de custo nem de gerações simultâneas agora; a `desktop-chat` mostra o
  custo acumulado e o teto de custo fica com a `chat-gateway` (`dec-064`).
- **CHK010 (`checklists/ux.md`)**: `tool_round` é obrigação da `desktop-chat` como indicação de progresso, com critério
  de aceite (`dec-065`).
- **CHK015 (`checklists/ux.md`)**: critérios de aceite obrigatórios na spec da `desktop-chat` (`dec-066`).

## Fora deste contrato

- Ferramentas oferecidas ao modelo, esquemas, resultados e prompt de sistema: [chat-tools.md](chat-tools.md)
  (interface interna da API, não HTTP).
- Tela, cartões de citação e visualizador de PDF: `desktop-chat`. Token externo, escopo de tokens e teto de custo:
  `chat-gateway` (usa o modo `read_only`).
