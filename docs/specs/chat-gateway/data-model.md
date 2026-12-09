# Data Model: Gateway externo do chat (chat-gateway)

**Feature**: `chat-gateway` | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md)

Todas as tabelas, colunas e restrições abaixo são **[PROPOSTA — a validar na implementação]**: nomes novos desta feature
(sintaxe em inglês; comentários e mensagens em português). Migração nova `src/artigo2md/store/migrations/0007_gateway.sql`,
somente aditiva (a última existente é `0006_chat.sql`; migrações aplicadas são imutáveis, conferidas por checksum).
Tabelas referenciadas e já existentes: `projects`, `chat_conversations`, `chat_messages` (fonte: `0001_initial.sql`,
`0002_project_api.sql`, `0006_chat.sql`).

Princípio de modelagem (precedente: chat-engine, Decision 12): **totais derivados não são colunas**. Custo acumulado,
contagem de respostas sem custo calculado e estado do token são calculados na leitura.

## Entity: GatewayToken (`gateway_tokens`)

| Campo | Tipo | Restrição | Descrição |
|-------|------|-----------|-----------|
| `id` | `bigint GENERATED ALWAYS AS IDENTITY` | PK | identificador exposto ao app (nunca o valor do token) |
| `label` | `text` | NOT NULL, `char_length(btrim(label)) BETWEEN 1 AND 200` | rótulo escolhido pelo app (limite por analogia com o título da conversa; PROPOSTA) |
| `token_hash` | `bytea` | NOT NULL, UNIQUE, `octet_length(token_hash) = 32` | SHA-256 do valor; o valor nunca é gravado (FR-008) |
| `cost_cap_usd` | `numeric` | NOT NULL, `cost_cap_usd > 0` | teto de custo acumulado (P4); unidade: dólar americano, como `cost_amount_usd`; máximo de US$ 10 por emissão, conferido no domínio (`ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD`, **[POLÍTICA — operador, dec-035]**); formato de entrada (decimal em texto, até 6 casas, sem expoente) e valor máximo em `gateway-local-http.md` (tarefa 1.7) |
| `expires_at` | `timestamptz` | NOT NULL, `expires_at > created_at` | validade obrigatória (P3, FR-009); máximo de 90 dias após a emissão, conferido no domínio (422), não por `CHECK`: o limite é configurável (`ARTIGO2MD_GATEWAY_MAX_VALIDITY_DAYS`, **[POLÍTICA — operador, dec-035]**) |
| `revoked_at` | `timestamptz` | NULL | preenchido pela revogação; nunca volta a NULL (idempotente) |
| `created_at` | `timestamptz` | NOT NULL, DEFAULT `now()` | |
| `last_used_at` | `timestamptz` | NULL | último pedido aceito |

**Estado derivado** (não coluna): `revoked` se `revoked_at IS NOT NULL`; senão `expired` se `expires_at <= now()`; senão
`active`. A revogação vence a expiração na exibição.

**Valores derivados na leitura** (consulta única sobre `chat_messages` das conversas do token):

| Valor | Cálculo |
|-------|---------|
| `computed_usd` | soma de `chat_messages.cost_amount_usd` onde `role = 'assistant'` e `cost_status = 'computed'`; `"0"` sem nenhuma |
| `unpriced_responses` | contagem de respostas `role = 'assistant'` com `cost_status IN ('unknown','unavailable')` |
| `local_zero_responses` | contagem com `cost_status = 'local_zero'` (informativo; nunca soma nem conta como sem custo) |
| `active_generations` | contagem de `chat_messages` com `status = 'generating'` das conversas do token |
| `unpriced_limit` | valor de N configurado (`ARTIGO2MD_GATEWAY_*`), exposto só para leitura do app |
| `blocked_reason` | `cost_cap_reached` se `computed_usd >= cost_cap_usd`; senão `unpriced_limit_reached` se `unpriced_responses >= unpriced_limit`; senão nulo; nulo se `state <> active` |

Todos os valores derivados vêm das mensagens das conversas do token: apagar conversas pelo app reduz `computed_usd`, `unpriced_responses` e `active_generations` (recuperação de token bloqueado, tarefa 1.6; contrato local, `blocked_reason`).

Transições: `active → revoked` (revogação) e `active → expired` (tempo); `expired → revoked` permitido (revogar token
expirado é aceito, sem efeito novo além de gravar `revoked_at` quando ainda nulo); `revoked` é final.

**Regras**: o valor do token (`a2m_gw_` + 43 caracteres base64url) é gerado na emissão e devolvido uma única vez; um token
sem escopo, sem validade futura ou sem teto positivo NÃO é emitido (FR-009; a recusa vem do domínio, 422).

## Entity: TokenProjectScope (`gateway_token_projects`)

| Campo | Tipo | Restrição | Descrição |
|-------|------|-----------|-----------|
| `token_id` | `bigint` | NOT NULL, FK `gateway_tokens(id)` | |
| `project_id` | `bigint` | NOT NULL, FK `projects(id) ON DELETE CASCADE` | projeto consultável |

PK composta `(token_id, project_id)`. O escopo é fixado na emissão e não muda (não existem operações de edição). Projeto
excluído sai do escopo por cascata; projeto arquivado continua na tabela e as perguntas nele são recusadas pela regra
da chat-engine (`project_archived`, 409). Emissão exige ≥ 1 projeto existente e ativo.

## Entity: ExternalConversation (`gateway_conversations`)

| Campo | Tipo | Restrição | Descrição |
|-------|------|-----------|-----------|
| `conversation_id` | `bigint` | PK, FK `chat_conversations(id) ON DELETE CASCADE` | conversa da chat-engine |
| `token_id` | `bigint` | NOT NULL, FK `gateway_tokens(id)` | token que a criou (isolamento, FR-011; custo, FR-015) |
| `created_at` | `timestamptz` | NOT NULL, DEFAULT `now()` | |

Índice `(token_id, conversation_id)`. **Gatilho** `gateway_conversations_require_read_only` (BEFORE INSERT): recusa a linha
se `chat_conversations.mode <> 'read_only'` (SC-004; precedente: `chat_proposals_require_job` em `0006_chat.sql`), e
`chat_conversations.project_id` MUST ser não nulo (P1). O `mode` da conversa já é imutável por contrato da chat-engine.
**Junção para o app** (tarefa 1.8, CHK046): a leitura de `chat_conversations` feita pelo app faz `LEFT JOIN gateway_conversations` e expõe `token_id` como `gateway_token_id` (nulo se não houver linha); não há coluna nova em `chat_conversations`. Conversa apagada pelo app (cascata) some daqui; mensagens e custo dela deixam de contar no acumulado do token (limite
conhecido: apagar conversas pelo app reduz o acumulado calculado; a `desktop-sharing` deve avisar. Alternativa descartada
nesta feature: manter ledger próprio de custo, que duplicaria a fonte de verdade — pendência listada em `plan.md`, "Riscos").

## Entity: AccessRecord (`gateway_access_records`)

| Campo | Tipo | Restrição | Descrição |
|-------|------|-----------|-----------|
| `id` | `bigint GENERATED ALWAYS AS IDENTITY` | PK | ordem de listagem (mais recente primeiro) |
| `occurred_at` | `timestamptz` | NOT NULL, DEFAULT `now()` | instante do pedido (ou da primeira ocorrência agregada) |
| `token_id` | `bigint` | NULL, FK `gateway_tokens(id)` | só quando o token foi reconhecido |
| `method` | `text` | NOT NULL, `CHECK (method IN ('GET','POST','PUT','PATCH','DELETE','HEAD','OPTIONS','OTHER'))` | método HTTP, de conjunto fixo; qualquer outro método vira `OTHER`, nunca texto livre do cliente (tarefas 1.2 e 1.3: `OPTIONS` é pré-voo de CORS) |
| `route` | `text` | NOT NULL | MODELO da rota (`/v1/conversations/{conversation_id}/messages`), ou `unmatched` para rota inexistente; nunca o caminho cru |
| `status` | `integer` | NOT NULL | status HTTP devolvido |
| `outcome` | `text` | NOT NULL, `CHECK (outcome IN (...))` com a lista fechada abaixo | código curto da lista fechada (tarefa 1.2, dec-038) |
| `origin` | `inet` | NULL | IP da origem quando válido (`CF-Connecting-IP` ou par); senão nulo |
| `occurrences` | `integer` | NOT NULL DEFAULT 1, `occurrences >= 1` | > 1 só nos registros agregados por limite de origem (research D8) |
| `source` | `text` | NOT NULL, `IN ('api','gateway')` | quem gravou (a API, ou o gateway via relato) |

**Lista fechada de `outcome` e quem a grava** (tarefa 1.2, CHK033; 22 valores; a mesma lista vale no `CHECK` da migração, no
contrato do relato e em `gateway-local-http.md`). Cada recusa possível por rota e status cai em exatamente um valor:

| `outcome` | Status | Situação | `source` |
|-----------|--------|----------|----------|
| `accepted` | 2xx | pedido atendido (inclui o `SSE` iniciado) | `api` |
| `token_invalid` | 401 | token ausente, repetido, fora do formato ou desconhecido | `gateway` (formato/ausente), `api` (desconhecido) |
| `token_expired` | 401 | token válido expirado (o cliente vê o mesmo 401) | `api` |
| `token_revoked` | 401 | token revogado (idem) | `api` |
| `project_not_allowed` | 403 | `project_id` fora do escopo, inexistente ou excluído | `api` |
| `not_found` | 404 | conversa de outro token ou inexistente | `api` |
| `route_not_found` | 404 | rota ou método que o gateway não tem | `gateway` |
| `rate_limited` | 429 | limite de requisições do token | `api` |
| `origin_blocked` | 429 | limite de recusas da origem (agregado) | `gateway` |
| `cost_cap_reached` | 403 | teto de custo | `api` |
| `unpriced_limit_reached` | 403 | limite de respostas sem custo calculado | `api` |
| `generation_limit` | 429 | limite de gerações simultâneas | `api` |
| `origin_not_allowed` | 403 | `Origin` fora da lista | `gateway` |
| `invalid_request` | 400 | corpo não-JSON, campo desconhecido, tipo errado, `Host` malformado ou duplicado | `api` (corpo), `gateway` (`Host`, e corpo recusado antes da API) |
| `validation_failed` | 422 | valor fora da faixa ou campo obrigatório ausente | `api` (corpo, caminho e paginação), `gateway` (o 422 que ele decide sozinho, antes de chamar a API) |
| `payload_too_large` | 413 | corpo acima do limite do gateway | `gateway` |
| `unsupported_media_type` | 415 | `Content-Type` diferente de `application/json` | `gateway` |
| `conversation_busy` | 409 | a conversa já gera | `api` |
| `project_archived` | 409 | projeto arquivado | `api` |
| `assistant_unavailable` | 503 | assistente/índice indisponível (nada foi enviado ao provedor) | `api` |
| `unavailable` | 503 | API/banco inalcançável ou código interno mapeado para `gateway_unavailable` | `gateway` |
| `internal_error` | 500 | defeito do próprio gateway ou da API | `gateway` (o seu), `api` (o seu) |

`GET /health` e o pré-voo `OPTIONS` aceito NÃO geram registro (decisões das tarefas 1.2, dec-038, e 1.3, dec-039; ver FR-020 e a nota de desvio na spec). A API grava os pedidos que chegam às rotas internas com
`X-Gateway-Token`; o gateway relata só os que ele mesmo encerrou, e nunca duplica o que a API gravou.

**Teto de linhas sem token**: no máximo `R` linhas com `token_id IS NULL` (padrão `R` = 10 000, **[POLÍTICA — operador, dec-024]**); ao gravar uma nova, as mais
antigas além do teto são removidas na mesma transação. Registros sem token são coalescidos por (`outcome`, `origin`, janela do
limite por origem) com `occurrences` (research D8).

Índice `(token_id, id DESC)` para a listagem do app. **Nunca grava**: valor ou prefixo de token, cabeçalhos, corpo, texto de
pergunta/resposta/trecho, título de conversa. A lista fechada de `outcome` é validada por `CHECK` na migração e pelo
contrato. Retenção (P8; tarefa 1.9.6, dec-048): **`origin` é dado pessoal de terceiros (IP)**. Linhas com `token_id` ficam até o app apagar por token (apagar não toca o token); linhas sem `token_id` ficam limitadas só pelo teto `R` e não têm apagamento manual nesta feature.

## Relacionamentos

```text
gateway_tokens 1──* gateway_token_projects *──1 projects
gateway_tokens 1──* gateway_conversations 1──1 chat_conversations 1──* chat_messages (custo, estado)
gateway_tokens 1──* gateway_access_records
```

## Estado em memória (fora do banco) — [PROPOSTA]

| Estado | Onde | Limite |
|--------|------|--------|
| lock por token e baldes de requisições por token | API (plano de controle) | uma entrada por token do banco; removida na revogação |
| baldes de recusas por origem, balde global | gateway | no máximo `M` origens (LRU) + 1 balde global; padrões `M` = 10 000 e balde global = 10 vezes o limite por origem, **[POLÍTICA — operador, dec-024]** |
| fila de registros a reportar | gateway | **1000 relatos** (`ARTIGO2MD_GATEWAY_REPORT_QUEUE_SIZE`), lote de 100 enviado a cada 5 s ou ao encher (research D10, [PROPOSTA — a aceitar]); excedente: descarta o relato mais antigo e incrementa um contador de descartes, sem conteúdo; o contador sai no log como número |

## Convenção de nomes e mapeamento

Colunas em `snake_case`; modelos Python em `src/artigo2md/store/models.py` (`GatewayToken`, `GatewayAccessRecord`, ...);
leitura/gravação em `Store` (`repository.py`); serialização à mão por funções `*_to_json` (padrão de `api/chat/serialize.py`),
com os mesmos nomes de campo do contrato.
