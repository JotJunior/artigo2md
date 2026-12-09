# Contrato HTTP: canal externo do gateway (chat-gateway)

**[Implementado e validado por teste — chat-gateway, tarefas 6.7 e 8.1]** As cinco rotas, os campos, os eventos e os códigos deste
arquivo são decisão desta feature (spec, "Regra de veracidade"; nenhum é afirmado como fato externo) e estão cobertos por
`tests/test_gateway_external.py` e `tests/test_gateway_contract_coverage.py`. Cada seção de rota leva a marca
`> **Implementada**`, conferida pelo teste de cobertura (mesma convenção de `docs/specs/chat-engine/contracts/chat-http.md`).
Valores numéricos padrão que ainda aguardam aceite do operador continuam marcados **PROPOSTA** em `research.md` D10.
Quem consome este contrato: clientes externos autorizados pelo dono do acervo (navegador não, por padrão — ver "Origem") e,
depois, a `desktop-sharing` (só o que está aqui).

Serviço: `artigo2md.gateway` (serviço `gateway` do compose), só na rede do compose, sem porta publicada no host. Convenções
herdadas (fonte: `docs/specs/chat-engine/contracts/chat-http.md`, texto de abertura): JSON UTF-8 em `snake_case`, datas ISO 8601
com fuso, ids inteiros, erro `{"error": {"code", "message"}}` com mensagem em português, documentação automática desligada
(`/docs`, `/redoc`, `/openapi.json` ⇒ 404). Campo novo opcional em resposta é compatível: o cliente MUST ignorar campos desconhecidos.

**Política de versão e de quebra (tarefa 1.9.6, CHK066, dec-051; prazo = **[POLÍTICA — operador, dec-035]**)**: o prefixo `/v1` só recebe mudanças ADITIVAS (rota nova, campo
opcional novo em resposta, valor novo em enum que o cliente deve tolerar). Mudança incompatível (remover ou renomear rota ou campo,
mudar tipo, significado ou status) exige `/v2` publicado em paralelo, com aviso aos operadores (nota de lançamento e documentação do
contrato) e **convivência mínima de 90 dias** entre a publicação do `/v2` e a retirada do `/v1`. O gateway não faz retirada antes
desse prazo.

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

- `Host`: exatamente um cabeçalho, de 1 a 255 bytes, sem caracteres de controle; ausente, duplicado ou malformado ⇒ `400
  invalid_request`. Qualquer `Host` bem formado é aceito (não há `ARTIGO2MD_GATEWAY_ALLOWED_HOSTS`); o valor nunca é usado para
  montar URL nem é registrado (tarefa 1.3, dec-039, CHK028).
- **Padrão (tarefa 1.9.6, CHK056, dec-050)**: recusa de `Origin` mantida por padrão; quem libera navegador é o operador, pela lista `ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS` (a `desktop-sharing` pode expô-la depois).
- `Origin` presente (pedido de navegador) ⇒ `403 origin_not_allowed`, salvo origem exata listada em
  `ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS` (vazia por padrão). Sem `Origin` (script, `curl`) é aceito.
- Com a lista preenchida (CHK029): pré-voo `OPTIONS` de origem listada ⇒ `204` sem corpo com `Access-Control-Allow-Origin` = origem
  exata, `Vary: Origin`, `Access-Control-Allow-Methods: GET, POST`, `Access-Control-Allow-Headers: Authorization, Content-Type`,
  `Access-Control-Expose-Headers: Retry-After`, sem `Access-Control-Allow-Credentials` e sem `Access-Control-Max-Age`; origem não
  listada ⇒ `403 origin_not_allowed`. `OPTIONS` não é rota do contrato e não entra no teste de cobertura; entra no conjunto
  fixo de `method` do registro. Detalhe em research D5.
- Corpo: só `application/json` (415) e até o limite do gateway (413), ambos antes de qualquer outra coisa.
- Limites com janela: algoritmo único "janela deslizante por registro de instantes" (research D7): no máximo `L` pedidos em
  qualquer intervalo de `W` s; `Retry-After` = `ceil(instante_mais_antigo + W - agora)`, inteiro em segundos, mínimo `1`.

## Códigos de erro (acrescentados; detalhe de status e mensagem)

| Status | `code` | Mensagem (pt) | Quando |
|--------|--------|---------------|--------|
| 401 | `gateway_token_invalid` | "Token inválido ou sem permissão para este acesso." | qualquer falha de credencial acima |
| 403 | `gateway_project_not_allowed` | "O projeto informado não está liberado para este token." | `project_id` fora do escopo do token (exista ou não) |
| 403 | `gateway_cost_cap_reached` | "O teto de custo deste token foi atingido." | custo acumulado calculado >= teto (FR-016) |
| 403 | `gateway_unpriced_limit_reached` | "Este token atingiu o limite de respostas sem custo calculado." | contagem sem custo calculado >= N (FR-017); distinto de `gateway_cost_cap_reached` |
| 429 | `gateway_rate_limited` | "Muitos pedidos em pouco tempo; tente de novo em alguns segundos." | limite de requisições do token ou de recusas da origem (FR-019); cabeçalho `Retry-After` (segundos inteiros) |
| 429 | `gateway_generation_limit` | "Há gerações demais em andamento para este token; aguarde uma terminar." | limite de gerações simultâneas (FR-018); **nunca** envia `Retry-After` (o fim de uma geração não é previsível; não há estimativa honesta; tarefa 1.7, dec-042, CHK058) |
| 503 | `gateway_unavailable` | "O serviço de conversa não está disponível agora." | API/banco inalcançável, sem detalhe interno |

Códigos reutilizados (mesmo significado de `chat-http.md`): `invalid_request` (400), `origin_not_allowed` (403), `not_found`
(404; também conversa de outro token), `conversation_busy` (409), `project_archived` (409), `payload_too_large` (413),
`unsupported_media_type` (415), `validation_failed` (422), `assistant_unavailable` (503, com a razão em português da
disponibilidade; nada foi enviado a provedor algum — FR-004 da chat-engine), `internal_error` (500).

### Ordem de decisão e etapas por rota (tarefa 1.1, Decisão dec-037; fecha api CHK049)

Etapas, na ordem; a primeira que falhar responde e as seguintes não são avaliadas:

| Etapa | Verificação | Erro |
|-------|-------------|------|
| E1 | forma do pedido: `Origin`, `Host`, `Content-Type`, tamanho | 403 `origin_not_allowed`, 400 `invalid_request`, 415, 413 |
| E2 | rota e método existem | 404 `not_found` |
| E3 | limite de recusas da origem | 429 `gateway_rate_limited` |
| E4 | formato do token | 401 `gateway_token_invalid` |
| E5 | token conhecido, não revogado, não expirado | 401 `gateway_token_invalid` |
| E6 | limite de requisições do token | 429 `gateway_rate_limited` |
| E7 | corpo e parâmetros (JSON, campos, faixas) | 400 `invalid_request`, 422 `validation_failed` |
| E8 | escopo (`project_id` do corpo) ou propriedade (conversa do token) | 403 `gateway_project_not_allowed`, 404 `not_found` |
| E9 | teto de custo | 403 `gateway_cost_cap_reached` |
| E10 | limite de respostas sem custo calculado | 403 `gateway_unpriced_limit_reached` |
| E11 | limite de gerações simultâneas | 429 `gateway_generation_limit` |
| E12 | conversa ocupada, projeto arquivado, índice, disponibilidade do assistente | 409 `conversation_busy`, 409 `project_archived`, 503 `assistant_unavailable` |
| E13 | geração (SSE) | `message_started` ... `message_final` |

Quais etapas valem em cada rota (`x` = vale; `-` = não se aplica; a coluna E12 diz o que dela se aplica):

| Rota | E1 | E2 | E3 | E4-E5 | E6 | E7 | E8 | E9-E11 | E12 | E13 |
|------|----|----|----|-------|----|----|----|--------|-----|-----|
| `GET /health` | x | x | - (não é recusa; ver `GET /health`) | - (sem credencial) | - | - | - | - | - | - |
| `POST /v1/conversations` | x | x | x | x | x | x | x (`project_id` no escopo) | **-** | só `project_archived` | - |
| `GET /v1/conversations/{conversation_id}` | x | x | x | x | x | x (id inteiro positivo) | x (propriedade) | **-** | - | - |
| `GET /v1/conversations/{conversation_id}/messages` | x | x | x | x | x | x (`limit`, `offset`) | x (propriedade) | **-** | - | - |
| `POST /v1/conversations/{conversation_id}/messages` | x | x | x | x | x | x | x (propriedade) | x | todas | x |

Regra (Decisão dec-037 (tarefa 1.1)): teto de custo, limite sem custo calculado e limite de gerações simultâneas bloqueiam **apenas**
`POST .../messages`, isto é, só o que inicia uma geração e contata o provedor (FR-016, FR-018). Criar conversa e ler as
próprias conversas e mensagens nunca contatam o provedor nem aumentam o custo, então um token no teto continua podendo ler o que
já gerou; a recusa de uma nova pergunta é que protege o gasto. O contrato interno segue a mesma regra
(`gateway-engine-http.md`).

### Códigos de erro vindos da API (tarefa 1.1; fecha api CHK052)

O gateway repassa ao cliente externo só os códigos deste contrato. Qualquer resposta da API fora dessa lista é mapeada para
**um único** `503 gateway_unavailable` com a mensagem fixa da tabela acima, sem repassar o código interno, o texto nem o
corpo da API. Mapeamento fechado:

| Origem (resposta da API ou falha de transporte) | O que o cliente externo recebe | O que vai ao registro local |
|-------------------------------------------------|--------------------------------|-----------------------------|
| `401 gateway_engine_key_invalid` | `503 gateway_unavailable` | `outcome = unavailable`, `status = 503`; o código interno só vai ao log filtrado do gateway (sem conteúdo) |
| `503 gateway_not_configured` | `503 gateway_unavailable` | idem |
| `503 database_unavailable` | `503 gateway_unavailable` | idem |
| `500 internal_error` ou qualquer 5xx não listado | `503 gateway_unavailable` | idem |
| API inalcançável, conexão recusada, tempo esgotado | `503 gateway_unavailable` | idem |
| código desconhecido (não listado neste contrato) | `503 gateway_unavailable` | idem |
| `500 internal_error` do próprio gateway (defeito dele) | `500 internal_error` | `outcome = internal_error`, `status = 500` |

Os códigos `401 gateway_token_invalid`, `403 gateway_*`, `429 gateway_*`, `404 not_found`, `409`, `422` e `assistant_unavailable`
que a API devolve com o mesmo significado deste contrato passam com o mesmo status e mensagem.

### Validação estrutural no gateway, identificadores e consulta (tarefa 6.7, dec-062)

O gateway monta o corpo interno só de campos já tipados e nunca repassa o corpo do cliente; por isso confere a ESTRUTURA antes de
chamar a API: corpo vazio, que não é JSON objeto ou com campo desconhecido (inclusive `mode`) ⇒ `400 invalid_request`; tipo errado
(`project_id` não inteiro, `title` ou `content` não texto) ⇒ `400`; `project_id` ou `content` ausente ou nulo, `project_id` fora de
`1..2^63-1` ⇒ `422 validation_failed`. A mensagem cita só o NOME do campo e o nome de um campo desconhecido nunca é devolvido. Os
limites de domínio de `title` (1 a 200) e de `content` (1 a 4000, sem NUL nem controle) são só da API. Desvio da ordem E4 a E7: para
um token bem formado mas desconhecido com corpo malformado a resposta é `400` e não `401`/`429`; nada vaza, pois ela não depende de o
token existir. `conversation_id` é inteiro positivo: não numérico, ou com mais de 64 dígitos (revisão de segurança 9.2, F2), ⇒ rota inexistente (`404 not_found`); `0` ou acima de `2^63-1` ⇒ `422`.
`limit` e `offset`: valor repetido ou não inteiro ⇒ `400`; fora da faixa ⇒ `422`; parâmetro de consulta desconhecido é ignorado e
nunca repassado. `/health/` (barra final) é `404 not_found`, nunca redirecionamento.

### Corpo malformado vs. valor inválido (tarefa 1.1; fecha api CHK050)

Regra única em todas as superfícies, a de `chat-http.md` ("formato do corpo → 400"): corpo que não é JSON objeto, campo
desconhecido (`extra="forbid"`) ou tipo errado ⇒ `400 invalid_request`; campo conhecido com valor fora da faixa ou ausente
quando obrigatório ⇒ `422 validation_failed` (a mensagem cita só o nome do campo). A superfície interna `access-records` segue a
mesma regra: campo desconhecido ⇒ `400 invalid_request`. O cliente externo só vê os dois códigos acima; nenhum erro de
validação interno chega a ele com outro código.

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

> **Implementada** (chat-gateway, tarefa 6.7)

`200 {"status": "ok", "service": "artigo2md-gateway", "version": "<versão do pacote>"}`. Sem credencial, não toca a API nem o banco. **Sem registro de acesso** e **fora do limite de recusas por origem** (decisão da tarefa 1.2, dec-038): a rota não é uma recusa, responde sem I/O (custo constante, não chama a API nem o banco) e por isso não é canal de exaustão do backend; só as guardas de forma (E1: `Host`, `Origin`, corpo) e a de rota/método (E2) se aplicam. Um `GET /health` com `Origin` fora da lista continua `403 origin_not_allowed`.

## `POST /v1/conversations`

> **Implementada** (chat-gateway, tarefa 6.7)

Cria uma conversa `read_only` sobre um projeto do escopo do token. Corpo (`extra="forbid"`):

```json
{"project_id": 3, "title": "string"}
```

- `project_id`: inteiro positivo, **obrigatório** (sem escopo "todos os projetos", P1). Ausente/nulo ⇒ 422 `validation_failed`.
- `title`: opcional, 1 a 200 caracteres após remover espaços das pontas (regra de `chat_conversations_title_check`).
- Qualquer outro campo, inclusive `mode`, ⇒ 400 `invalid_request` (o cliente não escolhe o modo, FR-006).
- `201` com `Conversation`. Erros: `gateway_project_not_allowed` (403: projeto fora do escopo, inexistente ou excluído; as três
  situações são indistinguíveis, research D4), `project_archived` (409), `gateway_token_invalid` (401), `gateway_rate_limited` (429),
  `invalid_request` (400), `validation_failed` (422), `gateway_unavailable` (503). **Não existe `404 not_found` nesta rota**
  (tarefa 1.1, CHK051): o escopo só contém projetos existentes (cascata em `gateway_token_projects`), e o `404` do store se o
  projeto sumir entre a checagem de escopo e a criação é mapeado para `403 gateway_project_not_allowed`. Esta rota NÃO aplica
  teto de custo, limite sem custo calculado nem limite de gerações (ver tabela de etapas por rota).

## `GET /v1/conversations/{conversation_id}`

> **Implementada** (chat-gateway, tarefa 6.7)

`200` com `Conversation` da conversa criada por este token. Conversa de outro token, do app ou inexistente ⇒ `404 not_found`
indistinguíveis (FR-011). Não aplica teto, limite sem custo calculado nem limite de gerações: ler a própria conversa nunca contata o provedor.

## `GET /v1/conversations/{conversation_id}/messages`

> **Implementada** (chat-gateway, tarefa 6.7)

Parâmetros: `limit` (1 a 500, padrão 100) e `offset` (>= 0) — valores de `conversations.py:39-41`. `200 {"messages": [Message]}` na ordem da
conversa. Mesma regra de 404 e mesma isenção de teto/limites da rota anterior.

## `POST /v1/conversations/{conversation_id}/messages`

> **Implementada** (chat-gateway, tarefa 6.7)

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
| `error` | `{"error": {"code": "gateway_unavailable", "message": "O serviço de conversa não está disponível agora."}}` — só quando o fluxo com a API se rompe antes de `message_final` (tarefa 1.4); mensagem fixa, sem texto interno |

Eventos que a API possa emitir e não constam acima (por exemplo `proposal_created`) são descartados pelo gateway e contados
sem conteúdo; nenhuma proposta é oferecida, listada nem confirmável por este canal (FR-006). O fluxo termina em `message_final`, ou em um único quadro `error` quando o fluxo gateway → API se rompe antes dele (conexão
caída, API que fecha sem `message_final`, ou silêncio acima do tempo limite de fluxo ocioso, research D10); depois do quadro
`error` o gateway encerra a conexão. A geração, se existir, é cancelada pela API (a desconexão do gateway é desconexão de cliente) e
a mensagem fica `interrupted`; o cliente reconcilia com `GET .../messages`. Antes do primeiro quadro, falha da API vira recusa
HTTP normal (`503 gateway_unavailable`). Cabeçalhos da resposta SSE, fixados pelo próprio gateway e não copiados da API:
`Content-Type: text/event-stream`, `Cache-Control: no-cache`, `X-Accel-Buffering: no` (mesmos de `chat-http.md`).
Desconexão do cliente cancela a geração (a mensagem fica `interrupted`); não há rota de cancelamento (P6). Revogação do token
durante a geração encerra a geração do mesmo modo e o último quadro traz `status = interrupted`.

Recusas antes do fluxo (status HTTP normal, sem SSE): as da "Ordem de decisão", mais `conversation_busy` (409) quando a conversa já
gera, `project_archived`, `assistant_unavailable` e `validation_failed`.

## Registro de acesso

Cada pedido recebido, aceito ou recusado, gera registro (FR-020) com campos e valores de `outcome` da lista fechada de
`data-model.md` (AccessRecord), que cobre todas as recusas dos códigos deste contrato. Exceções: `GET /health` (tarefa 1.2, dec-038) e pré-voo `OPTIONS` aceito (tarefa 1.3) não geram registro. Pedidos recusados pelo limite de origem e os sem token reconhecido são agregados e limitados (desvio controlado de FR-020, nota na spec). Nenhum registro nem log contém token, pergunta, resposta ou trecho (FR-021).
