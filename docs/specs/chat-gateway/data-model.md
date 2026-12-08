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
| `cost_cap_usd` | `numeric` | NOT NULL, `cost_cap_usd > 0` | teto de custo acumulado (P4); unidade: dólar americano, como `cost_amount_usd` |
| `expires_at` | `timestamptz` | NOT NULL, `expires_at > created_at` | validade obrigatória (P3, FR-009) |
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
Conversa apagada pelo app (cascata) some daqui; mensagens e custo dela deixam de contar no acumulado do token (limite
conhecido: apagar conversas pelo app reduz o acumulado calculado; a `desktop-sharing` deve avisar. Alternativa descartada
nesta feature: manter ledger próprio de custo, que duplicaria a fonte de verdade — pendência listada em `plan.md`, "Riscos").

## Entity: AccessRecord (`gateway_access_records`)

| Campo | Tipo | Restrição | Descrição |
|-------|------|-----------|-----------|
| `id` | `bigint GENERATED ALWAYS AS IDENTITY` | PK | ordem de listagem (mais recente primeiro) |
| `occurred_at` | `timestamptz` | NOT NULL, DEFAULT `now()` | instante do pedido (ou da primeira ocorrência agregada) |
| `token_id` | `bigint` | NULL, FK `gateway_tokens(id)` | só quando o token foi reconhecido |
| `method` | `text` | NOT NULL | método HTTP (valor do conjunto fixo do gateway; nunca texto livre do cliente) |
| `route` | `text` | NOT NULL | MODELO da rota (`/v1/conversations/{conversation_id}/messages`), ou `unmatched` para rota inexistente; nunca o caminho cru |
| `status` | `integer` | NOT NULL | status HTTP devolvido |
| `outcome` | `text` | NOT NULL | código curto da lista fechada do contrato (`accepted`, `token_invalid`, `token_expired`, `token_revoked`, `project_not_allowed`, `not_found`, `rate_limited`, `origin_blocked`, `cost_cap_reached`, `unpriced_limit_reached`, `generation_limit`, `origin_not_allowed`, `route_not_found`, `unavailable`) |
| `origin` | `inet` | NULL | IP da origem quando válido (`CF-Connecting-IP` ou par); senão nulo |
| `occurrences` | `integer` | NOT NULL DEFAULT 1, `occurrences >= 1` | > 1 só nos registros agregados por limite de origem (research D8) |
| `source` | `text` | NOT NULL, `IN ('api','gateway')` | quem gravou (a API, ou o gateway via relato) |

**Teto de linhas sem token**: no máximo `R` linhas com `token_id IS NULL` (padrão `R` = 10 000, **[POLÍTICA — operador, dec-024]**); ao gravar uma nova, as mais
antigas além do teto são removidas na mesma transação. Registros sem token são coalescidos por (`outcome`, `origin`, janela do
limite por origem) com `occurrences` (research D8).

Índice `(token_id, id DESC)` para a listagem do app. **Nunca grava**: valor ou prefixo de token, cabeçalhos, corpo, texto de
pergunta/resposta/trecho, título de conversa. A lista fechada de `outcome` é validada por `CHECK` na migração e pelo
contrato. Retenção: até o app apagar (P8); apagar não toca o token.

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
| fila de registros a reportar | gateway | tamanho limitado; excedente descartado e contado, sem conteúdo |

## Convenção de nomes e mapeamento

Colunas em `snake_case`; modelos Python em `src/artigo2md/store/models.py` (`GatewayToken`, `GatewayAccessRecord`, ...);
leitura/gravação em `Store` (`repository.py`); serialização à mão por funções `*_to_json` (padrão de `api/chat/serialize.py`),
com os mesmos nomes de campo do contrato.
