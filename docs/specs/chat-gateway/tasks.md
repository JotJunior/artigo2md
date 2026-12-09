# Tarefas artigo2md - chat-gateway (gateway externo do chat)

Escopo: backlog completo da feature `chat-gateway` (spec.md, plan.md, research.md, data-model.md, contracts/gateway-external-http.md, contracts/gateway-engine-http.md, contracts/gateway-local-http.md, quickstart.md e checklists api e security): fechamento dos gaps, ambiguidades e conflitos dos checklists, migração `0007_gateway.sql`, plano de controle do gateway na API (tokens, escopo, custo, limites, registro de acesso, rotas internas e rotas de gestão local), serviço de borda `artigo2md.gateway`, perfil opcional `tunnel` do compose com `cloudflared`, contratos publicados, testes e documentação do repositório.

**Legenda de status:**
- `[ ]` Pendente
- `[~]` Em andamento
- `[x]` Concluido
- `[!]` Bloqueado

**Legenda de criticidade:**
- `[C]` Critico - Impacto financeiro direto ou bloqueante
- `[A]` Alto - Funcionalidade essencial
- `[M]` Medio - Necessario mas sem urgencia imediata

**Convenções de teste (CLAUDE.md e constitution, Princípio IV):** `uv run pytest` é o gate do projeto e deve passar sem rede e sem Docker (fakes: `tests/fake_store.py`, `tests/fake_llm.py`, guarda de rede `tests/network_guard.py`). Testes que exigem Docker ficam atrás de `ARTIGO2MD_STACK=1` e só falam com um projeto Compose isolado `artigo2md-it-<hex>` (`tests/stack_isolation.py`; nunca `stack/up.sh`/`down.sh` do repositório, a imagem `artigo2md-api:local` nem as portas 5432, 5672, 8778 e 15672 da stack do usuário); os de banco usam `ARTIGO2MD_DB_TESTS=1`. O app desktop NÃO é tocado nesta feature (sem `cargo`/`npm`). Sintaxe 100% em inglês (tabelas, colunas, rotas, campos, variáveis, funções, arquivos); mensagens de erro e documentação em português.

**Convenção de veracidade (Constitution V):** nomes de rota, campo, tabela, variável e código de erro novos são **[PROPOSTA — a validar na implementação]**; valores numéricos de política vêm de research D10 (**[POLÍTICA — operador, dec-024]**) e são sempre lidos de variáveis `ARTIGO2MD_GATEWAY_*`, nunca fixados em código de teste. Nenhuma tarefa pode afirmar fato externo sem fonte rastreável; sem fonte, a tarefa registra bloqueio humano.

**Tarefas com decisão ou pendência humana (nunca presumir a resposta):** 1.9 aplica as decisões do dono sobre os 8 itens `{humano}` dos checklists (security CHK005, CHK018, CHK025, CHK031, CHK036, CHK039; api CHK056, CHK066), reunidos em UM bloqueio humano ao fim do `create-tasks`. As tarefas 3.1, 3.3, 3.4, 6.1, 7.3 e 8.1 dependem do resultado de 1.9. O digest da imagem `cloudflared` (7.3) e o consentimento do operador para ligar o túnel real são pendências humanas da implementação.

**Tier de entrega usado na geração deste backlog:** não informado nos `args` (feature-00c não propaga o tier); backlog gerado completo. Log de autenticação/autorização e trilha de auditoria (FR-020, FR-021) permanecem no backlog em qualquer tier.

---

## FASE 1 - Requisitos: gaps, ambiguidades e conflitos dos checklists

### 1.1 Fechar a ordem de decisão e os códigos de erro entre as superfícies (api CHK049, CHK050, CHK051, CHK052) `[A]`

Ref: checklists/api.md CHK049 [Ambiguity], CHK050 [Conflict], CHK051 [Ambiguity], CHK052 [Gap]; spec.md FR-016, FR-018, FR-025; contracts/gateway-external-http.md "Ordem de decisão" e "Códigos de erro"; contracts/gateway-engine-http.md "Códigos de erro", `POST /v1/gateway-engine/conversations` e `access-records`; docs/specs/chat-engine/contracts/chat-http.md ("formato do corpo → 400"). Bloqueia 2.1, 4.3, 4.4, 4.5, 6.7 e 8.1

- [x] 1.1.1 Montar, citando linha, a tabela rota × etapa da ordem de decisão (corpo/tipo, credencial, escopo, teto de custo, limite sem custo calculado, limite de gerações, limite de requisições) para as 4 rotas de conversa, dizendo quais etapas valem em cada uma; hoje a ordem do contrato externo é única e o contrato interno aplica teto, `unpriced` e limite de gerações também à criação de conversa, enquanto FR-016 fala só em "antes de iniciar qualquer geração"
- [x] 1.1.2 Registrar a Decisão (`state-decisions.sh register`, score >= 2) sobre se teto, `unpriced` e limite de gerações bloqueiam criar conversa e ler as próprias conversas, justificando por FR-016/FR-018 (leitura de conversa própria nunca contata o provedor)
- [x] 1.1.3 Unificar o código de campo desconhecido no corpo (conflito `400 invalid_request` do contrato externo e de `chat-http.md` contra `422 validation_failed` de `access-records`) e registrar a regra: o que o cliente externo vê e o que é só interno
- [x] 1.1.4 Resolver a ambiguidade de `POST /v1/conversations`: quando `404 not_found` é possível, dado que projeto inexistente e projeto fora do escopo devem responder igual (`403`, research D4); remover o `404` do contrato ou dizer exatamente a condição
- [x] 1.1.5 Definir o que o cliente externo recebe quando a API devolve códigos só internos ou de infraestrutura (`gateway_engine_key_invalid` 401, `gateway_not_configured` 503, `database_unavailable`, `internal_error`): mapeamento único para `gateway_unavailable`, sem vazar o código interno, e o que vai ao registro local
- [x] 1.1.6 Atualizar contracts/gateway-external-http.md ("Ordem de decisão", "Códigos de erro"), contracts/gateway-engine-http.md e quickstart.md (cenários 1.5, 1.6 e 4.x) conforme as Decisões
- [x] 1.1.7 Marcar CHK049, CHK050, CHK051 e CHK052 como `[x]` em checklists/api.md citando a Decisão e as seções alteradas

### 1.2 Fechar o registro de acesso: lista de `outcome`, desvio de FR-020/SC-008 e `GET /health` (security CHK033, CHK034, CHK035) `[C]`

Ref: checklists/security.md CHK033 [Conflict], CHK034 [Conflict], CHK035 [Ambiguity]; spec.md FR-007, FR-020, FR-021, SC-008; research D8; data-model AccessRecord; contracts/gateway-engine-http.md `access-records`; quickstart 5.1, 6.2; plan.md Riscos 8. Bloqueia 2.1, 3.4, 4.5, 6.6 e 8.3

- [x] 1.2.1 Enumerar todas as recusas possíveis por rota e status (400 `invalid_request`, 401, 403, 404, 409 `conversation_busy`/`project_archived`, 413, 415, 422, 429, 500, 503 `assistant_unavailable`, `Host` malformado, rota inexistente, método não permitido, `/health`) e dizer qual `outcome` da lista fechada cobre cada uma, ou qual `outcome` novo entra
- [x] 1.2.2 Separar o que a API grava (`source = 'api'`) do que o gateway recusa sozinho (413, 415, `Host` malformado, `origin_not_allowed`, `route_not_found`) e fechar o contrato do relato (`POST /v1/gateway-engine/access-records`) para esses casos, sem conteúdo
- [x] 1.2.3 Registrar a Decisão sobre `GET /health`: gera ou não registro de acesso e passa ou não pelo limite por origem (recomendação a avaliar: sem credencial, sem registro por pedido, mas contado no limite por origem para não virar canal de exaustão); justificar contra FR-007 e FR-020
- [x] 1.2.4 Emendar spec.md FR-020 e SC-008 com a nota do desvio controlado já aceito pelo operador (agregação por origem, coalescência dos registros sem token, teto R com descarte dos mais antigos), sem apagar o texto original, e uma entrada em Clarifications
- [x] 1.2.5 Atualizar data-model.md (lista fechada de `outcome` e o `CHECK`), contracts/gateway-engine-http.md, contracts/gateway-external-http.md ("Registro de acesso") e quickstart.md (5.1, 6.2)
- [x] 1.2.6 Marcar CHK033, CHK034 e CHK035 como `[x]` em checklists/security.md citando a Decisão e as seções alteradas

### 1.3 Fechar a borda: algoritmo da janela, regra de `Host` e CORS (security CHK023, CHK028, CHK029) `[A]`

Ref: checklists/security.md CHK023 [Ambiguity], CHK028 [Conflict], CHK029 [Gap]; spec.md FR-019, FR-025, Edge Cases (`Origin`); research D5, D7; contracts/gateway-external-http.md "Origem, `Host` e CORS"; data-model AccessRecord `method`; quickstart 6. Bloqueia 6.1, 6.5, 6.7 e 8.1; o CORS padrão depende também de 1.9 (api CHK056)

- [x] 1.3.1 Escolher e escrever UM algoritmo para a janela dos limites (research D7 diz "janela fixa deslizante simples"): janela fixa, janela deslizante por registro de instantes ou balde de fichas, com o efeito em rajadas na fronteira e o cálculo do `Retry-After` (inteiro em segundos, arredondado para cima)
- [x] 1.3.2 Resolver o conflito de `Host`: research D5 prevê `ARTIGO2MD_GATEWAY_ALLOWED_HOSTS` opcional, o contrato externo diz que `Host` "não é usado nem restringido"; escolher uma regra única e dizer o que acontece com `Host` ausente, malformado ou fora da lista
- [x] 1.3.3 Definir, para o caso de `ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS` preenchida: pré-voo `OPTIONS` (status, corpo), métodos permitidos, cabeçalhos permitidos (inclusive `Authorization`, `Content-Type`), `Access-Control-Max-Age` se houver, `allow_credentials=False`, e se `OPTIONS` entra no teste de cobertura e no conjunto fixo de `method` do registro
- [x] 1.3.4 Atualizar research.md D5 e D7, contracts/gateway-external-http.md ("Origem, `Host` e CORS", "Códigos de erro" para `Retry-After`), data-model.md (`method`) e quickstart.md (6.1 a 6.3)
- [x] 1.3.5 Marcar CHK023, CHK028 e CHK029 como `[x]` em checklists/security.md citando a Decisão e as seções alteradas

### 1.4 Quantificar filas, lotes, tempos limite e ruptura do fluxo SSE (security CHK027; api CHK061, CHK062) `[A]`

Ref: checklists/security.md CHK027 [Gap]; checklists/api.md CHK061 [Gap], CHK062 [Gap]; data-model "Estado em memória"; contracts/gateway-engine-http.md ("valor definido na implementação"); contracts/gateway-external-http.md `POST .../messages`; research D2, D9, D10; docs/specs/chat-engine/contracts/chat-http.md ("Desconexão do cliente", cabeçalhos do SSE). Bloqueia 3.4, 6.2, 6.4, 6.6 e 8.1

- [x] 1.4.1 Definir o tamanho da fila de relatos do gateway e o tamanho máximo do lote de `access-records` com valor e fonte (ou **[POLÍTICA]** marcada como proposta do plan a ser aceita, nunca número sem origem), e o que acontece no excedente (descartar e contar, sem conteúdo)
- [x] 1.4.2 Definir os tempos limite das chamadas gateway → API (conexão, leitura, fluxo ocioso) e a política de nova tentativa por rota: leituras idempotentes podem repetir; `POST .../messages` nunca repete; valores como variáveis `ARTIGO2MD_GATEWAY_*` com padrão e a justificativa
- [x] 1.4.3 Definir o que o cliente externo recebe quando o fluxo API → gateway se rompe antes de `message_final` (quadro de erro terminal sem texto interno, ou corte da conexão) e quais cabeçalhos de resposta do SSE o gateway repassa (`Cache-Control: no-cache`, `X-Accel-Buffering: no`, como em `chat-http.md`)
- [x] 1.4.4 Atualizar data-model.md ("Estado em memória"), research.md (D2, D9, D10), contracts/gateway-engine-http.md, contracts/gateway-external-http.md e quickstart.md (4.x e 1.x do SSE)
- [x] 1.4.5 Marcar CHK027, CHK061 e CHK062 como `[x]` nos checklists citando a Decisão e as seções alteradas

### 1.5 Registrar a prova de escopo de FR-010 em todas as ferramentas de leitura (security CHK009) `[C]`

Ref: checklists/security.md CHK009 [Gap]; spec.md FR-010, SC-002; research D2 fato 5, D4; src/artigo2md/api/chat/tools.py (`_scope_projects`, `get_collection_stats`, `get_neighbor_passage`). Bloqueia 4.3, 4.4 e 8.3

- [x] 1.5.1 Ler `src/artigo2md/api/chat/tools.py` e confirmar, citando arquivo e linha de fato lidos, que `search_passages`, `get_collection_stats` e `get_neighbor_passage` só alcançam projetos do escopo da conversa (a pista do checklist cita `tools.py:419` e `tools.py:444-450`; conferir, não copiar)
- [x] 1.5.2 Acrescentar a evidência a research.md D2 (fato 5) e D4, com a conclusão para cada uma das três ferramentas; se alguma ferramenta alcançar projeto fora do escopo, registrar bloqueio humano em vez de prosseguir
- [x] 1.5.3 Acrescentar ao quickstart.md (1.x e SC-002) o caso de teste de cada ferramenta com `ref` de outro projeto e estatística fora do escopo
- [x] 1.5.4 Marcar CHK009 como `[x]` em checklists/security.md citando a evidência (arquivo e linha)

### 1.6 Definir a recuperação de token bloqueado e a representação do bloqueio (security CHK007; api CHK069) `[A]`

Ref: checklists/security.md CHK007 [Gap]; checklists/api.md CHK069 [Gap]; spec.md FR-015, FR-016, FR-017; data-model GatewayToken (valores derivados), TokenProjectScope, ExternalConversation (cascata); contracts/gateway-local-http.md "Representação `GatewayToken`"; plan.md Riscos 1 e 5. Bloqueia 2.4, 3.2, 5.1 e 8.1; a política de reabilitação depende também de 1.9 (security CHK025)

- [x] 1.6.1 Definir como o dono reabilita acesso de um token bloqueado por teto ou por respostas sem custo calculado (reemitir token, ou apagar conversas pelo app) e registrar que apagar conversa reduz também `unpriced_responses` de FR-017, não só o custo calculado
- [x] 1.6.2 Definir como a representação `GatewayToken` expõe o bloqueio: campo derivado (`blocked_reason` com `cost_cap_reached | unpriced_limit_reached | null`) e o valor de N configurado, sem alterar `state` (`active | expired | revoked`); marcar o campo como proposta do contrato
- [x] 1.6.3 Atualizar plan.md (Riscos 1 e 5), data-model.md (valores derivados), contracts/gateway-local-http.md (`GatewayToken`, `GET /v1/gateway/tokens`) e quickstart.md (4.x e 3.x)
- [x] 1.6.4 Marcar CHK007 e CHK069 como `[x]` nos checklists citando a Decisão e as seções alteradas

### 1.7 Definir o formato de `cost_cap_usd`, a paginação de tokens e o `Retry-After` de gerações (api CHK045, CHK064, CHK058) `[M]`

Ref: checklists/api.md CHK045 [Gap], CHK064 [Gap], CHK058 [Ambiguity]; contracts/gateway-local-http.md `POST /v1/gateway/tokens` e `GET /v1/gateway/tokens`; data-model GatewayToken (`cost_cap_usd numeric > 0`); contracts/gateway-external-http.md "Códigos de erro" (`gateway_generation_limit`); docs/specs/chat-engine/contracts/chat-http.md (representação de custo). Bloqueia 2.1, 5.1 e 6.7

- [x] 1.7.1 Especificar o formato aceito de `cost_cap_usd` na entrada (decimal em texto: notação sem expoente, ponto como separador, máximo de casas decimais, valor máximo ou ausência dele, valor `0` e negativo recusados com `422` e mensagem em português), alinhado à representação de custo da chat-engine
- [x] 1.7.2 Decidir entre paginar `GET /v1/gateway/tokens` (`limit`/`offset`, padrão e máximo como `DEFAULT_PAGE`/`MAX_PAGE` de `conversations.py`) ou impor um teto de tokens ativos que dispense paginação; registrar a Decisão
- [x] 1.7.3 Definir o critério de `Retry-After` em `gateway_generation_limit` (sempre enviado com estimativa fixa, ou nunca enviado porque o fim da geração não é previsível) e escrever no contrato
- [x] 1.7.4 Atualizar contracts/gateway-local-http.md, contracts/gateway-external-http.md, data-model.md e quickstart.md
- [x] 1.7.5 Marcar CHK045, CHK064 e CHK058 como `[x]` nos checklists citando a Decisão

### 1.8 Expor a marca de conversa externa ao app (api CHK046) `[A]`

Ref: checklists/api.md CHK046 [Gap]; spec.md P2, "Origem" e fronteira de escopo (`desktop-sharing`); contracts/gateway-local-http.md; docs/specs/chat-engine/contracts/chat-http.md (representação `Conversation`); plan.md "Project Structure" (`conversations.py` refatorado "sem mudar comportamento"); docs/roadmap.md item 16. Bloqueia 2.3, 4.2 e 8.1

- [x] 1.8.1 Verificar em `docs/roadmap.md` (item 16) e na spec o que a `desktop-sharing` precisa para listar conversas externas identificadas; citar o texto, sem presumir
- [x] 1.8.2 Registrar a Decisão sobre o mínimo que esta feature expõe: p. ex. campo derivado opcional em `Conversation` do app (`external`, `token_id`) ou rota local de consulta por token; avaliar o efeito sobre o contrato `chat-http.md` (campo novo opcional é compatível) e sobre o plano de `conversations.py`
- [x] 1.8.3 Atualizar spec.md (P2 e a fronteira de escopo, se mudar o que entra), plan.md ("Project Structure" e "Riscos"), data-model.md (junção com `gateway_conversations`), contracts/gateway-local-http.md e, se tocar a representação da chat-engine, `docs/specs/chat-engine/contracts/chat-http.md` como emenda aditiva
- [x] 1.8.4 Marcar CHK046 como `[x]` em checklists/api.md citando a Decisão

### 1.9 Aplicar as decisões do dono sobre os 8 itens `{humano}` (security CHK005, CHK018, CHK025, CHK031, CHK036, CHK039; api CHK056, CHK066) `[C]`

Ref: checklists/security.md CHK005, CHK018, CHK025, CHK031, CHK036, CHK039 {humano}; checklists/api.md CHK056, CHK066 {humano}; spec.md FR-009, FR-018, FR-019, FR-020, FR-022, P8; research D2 ("Limite do isolamento"), D5, D10, D11; plan.md Riscos 6 e 9; constitution Princípio I, Exceção B. **Pendência humana: os 8 itens estão reunidos em UM bloqueio humano registrado ao fim do `create-tasks`; esta tarefa só executa depois da resposta do operador (nunca presumir).** Bloqueia 3.1, 3.3, 3.4, 6.1, 7.3 e 8.1

- [x] 1.9.1 Ler a resposta do bloqueio humano (`bloqueios.sh list`) e registrar uma Decisão por item, citando a opção escolhida e a recomendação do agente; item sem resposta permanece `[ ]` e a tarefa encerra a onda com bloqueio
- [x] 1.9.2 Aplicar CHK005 (limite superior de validade e de teto de custo) em spec.md FR-009, data-model.md (`expires_at`, `cost_cap_usd`) e contracts/gateway-local-http.md (`POST /v1/gateway/tokens`), com variáveis `ARTIGO2MD_GATEWAY_*` se o limite for configurável
- [x] 1.9.3 Aplicar CHK025 (limite global de gerações simultâneas e de tokens ativos) em spec.md FR-018, research D10, data-model.md e quickstart.md 4.x, ou registrar a aceitação explícita do risco
- [x] 1.9.4 Aplicar CHK018 (risco residual de gateway comprometido alcançar as rotas sem autenticação da API) em plan.md Riscos 6 e em `docs/roadmap.md` (mitigação estrutural), sem implementar a mitigação nesta feature se o dono decidir adiá-la
- [x] 1.9.5 Aplicar CHK031 (confidencialidade em trânsito dependente da borda Cloudflare e HTTP na rede `edge`) em research D5/D11, plan.md Riscos 9 e no aviso que a `desktop-sharing` mostrará; aplicar CHK039 (`TUNNEL_TOKEN` por ambiente ou `TUNNEL_TOKEN_FILE`) em research D11, FR-022 e quickstart.md 7.x
- [x] 1.9.6 Aplicar CHK036 (retenção sem prazo do IP de terceiros, inclusive linhas sem token) em spec.md P8, data-model.md (`origin`, retenção) e contracts/gateway-local-http.md; aplicar CHK056 (CORS e navegador por padrão) em research D5 e contracts/gateway-external-http.md; aplicar CHK066 (política de quebra e descontinuação do contrato externo) em contracts/gateway-external-http.md
- [x] 1.9.7 Marcar os 8 itens como `[x]` nos checklists citando a Decisão e o artefato alterado

---

## FASE 2 - Fundação: migração, modelos, repositório e paridade do fake

### 2.1 Migração `0007_gateway.sql` `[A]`

Ref: data-model.md (4 entidades); plan.md "Project Structure"; research D3, D6, D8; src/artigo2md/store/migrations/0006_chat.sql (precedente `chat_proposals_require_job`); FR-006, FR-008, FR-009, FR-011, FR-020, SC-004. Depende de 1.1, 1.2, 1.7

- [x] 2.1.1 Criar `src/artigo2md/store/migrations/0007_gateway.sql` com `gateway_tokens` (`token_hash bytea UNIQUE`, `octet_length = 32`, `cost_cap_usd > 0`, `expires_at > created_at`, `char_length(btrim(label)) BETWEEN 1 AND 200`), conforme data-model.md
- [x] 2.1.2 Criar `gateway_token_projects` (PK composta, FK `projects ON DELETE CASCADE`) e `gateway_conversations` (PK = `chat_conversations(id) ON DELETE CASCADE`, índice `(token_id, conversation_id)`)
- [x] 2.1.3 Criar o gatilho `gateway_conversations_require_read_only` (BEFORE INSERT: recusa `mode <> 'read_only'` e `project_id IS NULL`), no padrão de `chat_proposals_require_job`
- [x] 2.1.4 Criar `gateway_access_records` com `CHECK` da lista fechada de `outcome` e do conjunto fixo de `method` (conforme 1.2 e 1.3), `source IN ('api','gateway')`, `occurrences >= 1`, índice `(token_id, id DESC)`
- [x] 2.1.5 Escrever o teste de migração (padrão dos testes de store existentes: aplicação em ordem, idempotência, presença das constraints e do gatilho); testes que exigem banco real atrás de `ARTIGO2MD_DB_TESTS=1`
- [x] 2.1.6 Rodar `uv run pytest` e conferir que a lista de migrações e qualquer teste de contagem de migrações do repositório reflete a nova

### 2.2 Modelos e erros do store `[A]`

Ref: data-model.md "Convenção de nomes e mapeamento"; plan.md "Convenções de Borda"; src/artigo2md/store/models.py. Depende de 2.1

- [x] 2.2.1 Adicionar `GatewayToken` e `GatewayAccessRecord` em `models.py` como dataclasses com `__post_init__`, seguindo as invariantes do data-model (teto > 0, validade futura, `occurrences >= 1`)
- [x] 2.2.2 Adicionar o modelo do valor derivado de uso (`computed_usd`, `unpriced_responses`, `local_zero_responses`, `active_generations`) e o estado derivado (`active | expired | revoked`, revogação vence expiração)
- [x] 2.2.3 Adicionar as exceções de domínio do store usadas pelo plano de controle (token inexistente, escopo inválido, projeto arquivado ou inexistente na emissão)
- [x] 2.2.4 Testes unitários dos modelos (invariantes, estado derivado, precedência revogado > expirado, `"0"` sem custo calculado)

### 2.3 Repositório: emissão, escopo e revogação de tokens `[A]`

Ref: data-model.md GatewayToken e TokenProjectScope; research D3, D4; contracts/gateway-local-http.md; src/artigo2md/store/repository.py; FR-008, FR-009, FR-012, FR-013. Depende de 2.2 e de 1.8

- [x] 2.3.1 Implementar a emissão em transação única (`token`, escopo ≥ 1 projeto existente e ativo, hash SHA-256 de 32 bytes), sem nunca receber nem gravar o valor
- [x] 2.3.2 Implementar a busca por hash (comparação em tempo constante na camada de serviço; no banco só igualdade do hash) e a atualização de `last_used_at` só em pedido aceito
- [x] 2.3.3 Implementar revogação idempotente (`revoked_at` só se nulo, nunca volta a NULL), revogação de todos os ativos e a listagem de tokens (com paginação ou teto, conforme 1.7)
- [x] 2.3.4 Implementar a leitura do escopo do token e a regra de projeto excluído (cascata) e arquivado (continua na tabela)
- [x] 2.3.5 Testes do repositório com `fake_store`/banco opt-in: emissão sem escopo/validade/teto é recusada, revogação idempotente, expirado → revogado permitido, listagem sem o valor do token

### 2.4 Repositório: conversas externas, uso derivado e registros de acesso `[A]`

Ref: data-model.md ExternalConversation e AccessRecord; research D6, D8; FR-011, FR-015, FR-017, FR-020, SC-004, SC-008. Depende de 2.2, 1.2, 1.6 e 1.8

- [x] 2.4.1 Implementar a criação de conversa externa (`chat_conversations` `read_only` + `gateway_conversations`) em transação, e a leitura que só devolve conversa do próprio token (conversa alheia ou do app = inexistente)
- [x] 2.4.2 Implementar a consulta única de valores derivados sobre `chat_messages` das conversas do token (`computed_usd`, `unpriced_responses`, `local_zero_responses`, `active_generations`), sem somar `unknown`, `unavailable` nem `local_zero`
- [x] 2.4.3 Implementar a gravação de registros de acesso com coalescência dos registros sem token por (`outcome`, `origin`, janela) e o teto `R` com descarte dos mais antigos na mesma transação
- [x] 2.4.4 Implementar a listagem de registros por token (mais recentes primeiro, paginada) e o apagamento por token que não toca o token
- [x] 2.4.5 Testes: isolamento entre tokens, gatilho recusando conversa não `read_only`, derivados com os 5 `cost_status`, cascata ao apagar conversa reduz custo e `unpriced_responses`, teto `R`, ausência de campos de conteúdo

### 2.5 Paridade do `fake_store` `[A]`

Ref: tests/fake_store.py; CLAUDE.md ("Os testes usam um canal AMQP falso..." e padrão dos fakes); FR-027. Depende de 2.3 e 2.4

- [x] 2.5.1 Implementar no `fake_store` todas as operações novas do repositório com as mesmas invariantes (inclusive o gatilho de `read_only` e a cascata)
- [x] 2.5.2 Escrever teste de paridade que executa os mesmos cenários contra o fake (sempre) e contra o banco (`ARTIGO2MD_DB_TESTS=1`)
- [x] 2.5.3 Rodar `uv run pytest` e conferir que nenhum teste existente quebrou

---

## FASE 3 - Plano de controle: lógica pura

### 3.1 Geração e validação de token (`api/gateway/tokens.py`) `[C]`

Ref: research D3, D4; contracts/gateway-external-http.md "Autorização"; FR-007, FR-008, FR-009; checklists/security.md CHK001 a CHK005 (CHK005 resolvido em 1.9). Depende de 1.9

- [x] 3.1.1 Gerar o token `a2m_gw_` + 32 bytes aleatórios em base64url (43 caracteres) com `secrets`, e calcular SHA-256 (`hashlib`)
- [x] 3.1.2 Implementar a expressão de formato do token (recusa antes de qualquer consulta ao banco) e a regra "exatamente um cabeçalho `Authorization` com esquema `Bearer`"
- [x] 3.1.3 Implementar a validação de emissão: rótulo, escopo, validade futura e teto positivo no formato de 1.7, mais os limites superiores decididos em 1.9; mensagens de erro em português citando só o nome do campo
- [x] 3.1.4 Implementar a decisão de estado por pedido a cada chamada, sem cache: desconhecido, expirado, revogado, ativo; o motivo real só vai ao registro, o cliente recebe o 401 único
- [x] 3.1.5 Testes: formato, entropia mínima de tamanho, hash estável, cabeçalho duplicado ou esquema errado, token em query recusado, ausência do valor em qualquer representação de erro

### 3.2 Custo, teto e respostas sem custo calculado (`api/gateway/usage.py`) `[C]`

Ref: research D6; spec.md FR-015, FR-016, FR-017, SC-005; plan.md Riscos 1 e 5; src/artigo2md/api/chat/cycle.py (fato sobre `unavailable` na desconexão); contracts/gateway-external-http.md (`gateway_cost_cap_reached`, `gateway_unpriced_limit_reached`). Depende de 1.6 e 2.4

- [x] 3.2.1 Implementar a checagem antes de gerar: custo acumulado `>= teto` recusa; `unpriced_responses >= N` recusa com código distinto; N lido de variável com padrão 3 (**[POLÍTICA — operador, dec-024]**)
- [x] 3.2.2 Tratar o teto menor que uma resposta (a primeira pergunta passa, a seguinte é recusada) e quantificar o excesso máximo sob concorrência (custo das gerações em andamento no instante da checagem, SC-005)
- [x] 3.2.3 Implementar o cálculo do estado de bloqueio exposto ao app (`blocked_reason`, 1.6) a partir dos valores derivados, sem alterar `state`
- [x] 3.2.4 Testes: matriz dos 5 `cost_status` (`computed`, `unknown`, `unavailable`, `local_zero`, ausente), teto exato, N exato, desconexão contando como `unavailable`, apagar conversa reduzindo o acumulado

### 3.3 Limites: requisições por token, lock por token e gerações simultâneas (`api/gateway/limits.py`) `[A]`

Ref: research D6, D7, D10; spec.md FR-013, FR-018, FR-019, SC-006, SC-007; contracts/gateway-external-http.md (`gateway_rate_limited`, `gateway_generation_limit`); checklists/security.md CHK020, CHK025 (decidido em 1.9). Depende de 1.3, 1.7 e 1.9

- [x] 3.3.1 Implementar o limite de requisições por token com o algoritmo escolhido em 1.3 (padrão 30 por 60 s, **[POLÍTICA — operador, dec-024]**), `Retry-After` em segundos inteiros, estado em memória removido na revogação
- [x] 3.3.2 Implementar o lock por token que serializa a checagem de teto, de `unpriced` e de gerações simultâneas com o início da geração (padrão de 1 geração por token), de modo que pedidos concorrentes não ultrapassem o limite
- [x] 3.3.3 Implementar o registro das gerações em andamento por token e o encerramento delas na revogação, sob o mesmo lock (FR-013), sem afetar tokens diferentes
- [x] 3.3.4 Aplicar o que 1.9 decidiu sobre limite global de gerações e de tokens ativos (CHK025), ou o registro de aceitação do risco
- [x] 3.3.5 Testes com relógio injetável: excedente recusado, uso dentro do limite nunca recusado (SC-006), concorrência de N pedidos simultâneos, revogação durante geração, tokens independentes

### 3.4 Registro de acesso: relato, coalescência e teto `R` (`api/gateway/records.py`) `[A]`

Ref: research D8; data-model.md AccessRecord; spec.md FR-020, FR-021, SC-008; contracts/gateway-engine-http.md `access-records`; checklists/security.md CHK032, CHK036 (decidido em 1.9). Depende de 1.2, 1.4, 1.9 e 2.4

- [x] 3.4.1 Implementar a montagem do registro da API (`source = 'api'`) a partir de rota-modelo, método do conjunto fixo, status, `outcome` e `origin` válido (`inet`) ou nulo; rota inexistente vira `unmatched`
- [x] 3.4.2 Implementar a validação do lote relatado pelo gateway (`source = 'gateway'`): tamanho máximo de 1.4, `extra="forbid"`, valores só da lista fechada, nunca texto livre do cliente
- [x] 3.4.3 Implementar a coalescência dos registros sem token e o teto `R`, e a retenção/IP conforme a decisão de 1.9 (CHK036)
- [x] 3.4.4 Testes: nenhum campo de conteúdo, token ou cabeçalho em registro, em log nem em saída padrão (marcadores únicos procurados, SC-008), lote acima do máximo, `outcome` desconhecido recusado

### 3.5 Serviço do plano de controle (`api/gateway/service.py`) `[A]`

Ref: plan.md "Project Structure" (`service.py`); research D2, D4, D6; spec.md FR-007 a FR-020. Depende de 3.1, 3.2, 3.3 e 3.4

- [x] 3.5.1 Compor tokens, uso, limites e registros num serviço único exposto em `Services` (`api/deps.py`), com a ordem de decisão fechada em 1.1
- [x] 3.5.2 Implementar a operação "autorizar pedido" (credencial interna já validada + token externo + projeto/conversa) devolvendo decisão e `outcome` para o registro, sempre com o mesmo corpo de erro para falha de credencial (FR-007)
- [x] 3.5.3 Implementar a operação "iniciar geração" (checagens de teto, `unpriced`, gerações e limite de requisições sob o lock) e "encerrar geração"
- [x] 3.5.4 Testes de integração do serviço com `fake_store` e `fake_llm`: nenhum pedido recusado chega ao provedor (SC-001), ordem de decisão por rota (1.1), 404 para conversa alheia igual a inexistente

---

## FASE 4 - Plano de controle na API: credencial interna e rotas `gateway-engine`

### 4.1 Configuração, erros novos e `require_gateway_engine` `[C]`

Ref: research D2 ("Credencial interna"), D10; contracts/gateway-engine-http.md "Autorização" e "Códigos de erro"; src/artigo2md/api/security.py, errors.py, settings.py, deps.py; FR-004, FR-005; checklists/security.md CHK015, CHK016. Depende de 1.1

- [x] 4.1.1 Ler `ARTIGO2MD_GATEWAY_ENGINE_KEY` e as variáveis `ARTIGO2MD_GATEWAY_*` em `api/settings.py` (comprimento mínimo de 16 caracteres, diferente do token do app; mal configurada ⇒ `503 gateway_not_configured`)
- [x] 4.1.2 Adicionar os códigos `gateway_*` em `api/errors.py` com mensagens em português e status do contrato
- [x] 4.1.3 Implementar `require_gateway_engine` em `api/security.py` com `tokens_match` (tempo constante), sem tocar `_authorize_assistant`, exigindo a credencial interna e o `X-Gateway-Token`/`X-Gateway-Origin` no formato conferido
- [x] 4.1.4 Testes: credencial ausente, curta, igual ao token do app, errada, certa; token do app recusado como credencial interna (FR-004); token do gateway recusado como token do app nas rotas `/v1/conversations` e `/v1/assistant`

### 4.2 Extrair a função compartilhada de `post_message` em `conversations.py` `[A]`

Ref: plan.md "Project Structure" (`conversations.py`: "sem mudar comportamento"); research D2; src/artigo2md/api/routes/conversations.py; spec.md FR-006, SC-004; resultado de 1.8. Depende de 1.8

- [x] 4.2.1 Mapear, citando linha, o que `post_message` faz hoje (validação, lock da conversa, `ChatEngine`, SSE, desconexão) e o que precisa ser reaproveitado pela rota interna
- [x] 4.2.2 Extrair a função compartilhada sem mudar o comportamento observável da rota do app; aplicar a emenda aditiva de 1.8: campo `gateway_token_id` na representação `Conversation` do app E na tabela de `docs/specs/chat-engine/contracts/chat-http.md` (juntos, para `tests/test_api_chat_contract.py` seguir verde)
- [x] 4.2.3 Rodar a suíte `tests/test_chat_*` existente e confirmar que passa sem alteração (regressão da chat-engine)
- [x] 4.2.4 Teste novo que prova que a função compartilhada, chamada com conversa `read_only`, nunca cria nem oferece `propose_action`

### 4.3 Rotas internas de conversa: criar, ler e listar mensagens `[A]`

Ref: contracts/gateway-engine-http.md (`POST /v1/gateway-engine/conversations`, `GET .../conversations/{id}`, `GET .../messages`); research D2, D4; FR-006, FR-010, FR-011, FR-016; SC-002. Depende de 1.1, 1.5, 3.5, 4.1 e 4.2

- [x] 4.3.1 Criar `api/routes/gateway_engine.py` e incluí-lo em `api/routes/__init__.py`; `extra="forbid"` na entrada; campo `mode` recusado; conversa sempre `read_only`
- [x] 4.3.2 Implementar `POST .../conversations` (escopo do token, projeto fora do escopo e "todos os projetos" recusados com 403 uniforme, projeto arquivado/excluído) conforme a ordem de decisão de 1.1
- [x] 4.3.3 Implementar `GET .../conversations/{id}` e `GET .../messages` (paginação com `DEFAULT_PAGE`/`MAX_PAGE`), devolvendo 404 igual para conversa alheia e inexistente
- [x] 4.3.4 Testes: 50 tentativas de projeto/conversa fora do escopo sem vazamento (SC-002), cada ferramenta de leitura confinada ao escopo (1.5), `Origin` recusado nas rotas `POST`

### 4.4 Rota interna da pergunta com SSE, teto e revogação `[C]`

Ref: contracts/gateway-engine-http.md `POST .../messages`; research D2, D6, D9; spec.md FR-013, FR-016 a FR-019, SC-005, SC-007; checklists/security.md CHK004, CHK006, CHK021, CHK022. Depende de 1.1, 3.5, 4.1, 4.2

- [x] 4.4.1 Implementar `POST .../conversations/{id}/messages` reutilizando a função extraída em 4.2, com as checagens de teto, `unpriced`, gerações e requisições sob o lock do token antes de qualquer chamada ao provedor
- [x] 4.4.2 Reconferir validade e revogação do token a cada pedido e durante a geração (expiração durante a geração e revogação encerram o fluxo e a geração sem vazar texto interno)
- [x] 4.4.3 Garantir que desconexão do cliente cancela a geração e que o custo `unavailable` resultante conta em `unpriced_responses` (plan.md Riscos 5)
- [x] 4.4.4 Testes: teto atingido recusa sem chamada ao provedor (SC-005), concorrência de pedidos com excesso máximo, revogação durante a geração encerra 100% das gerações (SC-007), `proposal_created` nunca emitido, instruções plantadas em trechos não criam proposta nem job (SC-003)

### 4.5 Rota interna de relato de registros de acesso `[A]`

Ref: contracts/gateway-engine-http.md `POST /v1/gateway-engine/access-records`; research D8; spec.md FR-020, FR-021; resultado de 1.2 e 1.4. Depende de 1.2, 1.4, 3.4 e 4.1

- [x] 4.5.1 Implementar a rota com lote limitado, `extra="forbid"` e o código de erro unificado em 1.1; gravar com `source = 'gateway'`
- [x] 4.5.2 Aplicar a coalescência dos registros sem token e o teto `R` ao relato
- [x] 4.5.3 Testes: lote válido, lote acima do máximo, `outcome` fora da lista, campo extra, ausência de conteúdo no registro e nos logs da API

### 4.6 Higiene de log, recusa cruzada e `Host` fixo da chamada interna `[C]`

Ref: research D2 ("Cada chamada interna carrega DOIS segredos", `Host` fixo em `127.0.0.1` pelo `HostGuard`), D8; spec.md FR-004, FR-021, SC-008; plan.md Riscos 7 e 10. Depende de 4.1, 4.3, 4.4 e 4.5

- [x] 4.6.1 Garantir que nenhuma rota nova grava valor ou prefixo de token, cabeçalhos, corpo ou texto de conversa em log, em exceção ou em mensagem de erro
- [x] 4.6.2 Garantir que a API recusa, nas rotas internas, qualquer cabeçalho `Authorization` do cliente externo repassado por engano (o gateway monta os cabeçalhos do zero; a API só confia em `X-Gateway-*` quando a credencial interna confere)
- [x] 4.6.3 Teste de SC-008 na API: marcadores únicos de token, pergunta, resposta e trecho procurados em tabelas, logs e saída padrão após um roundtrip completo
- [x] 4.6.4 Rodar `uv run pytest` e conferir que o isolamento de imports da API (`tests/test_api_isolation.py`, `tests/test_chat_isolation.py`) continua verde

---

## FASE 5 - Gestão local para o app (token do app)

### 5.1 Rotas de emissão e listagem de tokens `[C]`

Ref: contracts/gateway-local-http.md (`POST /v1/gateway/tokens`, `GET /v1/gateway/tokens`, "Representação `GatewayToken`"); research D3; spec.md FR-008, FR-009, FR-012, P5; src/artigo2md/api/routes (padrão de `OriginGuard`). Depende de 1.6, 1.7, 3.1 e 3.2

- [x] 5.1.1 Criar `api/routes/gateway_admin.py` com autorização pelo token do app e política de `Origin` do contrato (`GET` segue `OriginGuard`, `POST`/`DELETE` recusam qualquer `Origin`)
- [x] 5.1.2 Implementar `POST /v1/gateway/tokens` devolvendo o valor do token uma única vez na resposta, com validação de rótulo, escopo, validade e teto (1.7, 1.9) e `422` do domínio quando faltar algum
- [x] 5.1.3 Implementar `GET /v1/gateway/tokens` com a representação `GatewayToken` (identificador, rótulo, escopo, validade, teto, estado, custo acumulado, contagem sem custo calculado, bloqueio, último uso) e paginação ou teto conforme 1.7
- [x] 5.1.4 Testes: valor do token só na resposta da emissão, nunca na listagem nem em log (FR-008), token do gateway recusado nesta superfície, emissão sem escopo/validade/teto recusada, estado derivado com precedência revogado > expirado

### 5.2 Revogação, revogar todos e encerramento de gerações `[C]`

Ref: contracts/gateway-local-http.md (`revoke`, `revoke-all`); research D6 ("Revogação"); spec.md FR-013, FR-014, SC-007; checklists/security.md CHK006. Depende de 3.3 e 5.1

- [x] 5.2.1 Implementar `POST /v1/gateway/tokens/{token_id}/revoke` idempotente, que encerra as gerações em andamento do token sob o mesmo lock das perguntas
- [x] 5.2.2 Implementar `POST /v1/gateway/tokens/revoke-all` para todos os tokens ativos, também idempotente
- [x] 5.2.3 Garantir que o pedido seguinte de um token revogado responde o 401 único e que o estado em memória do token é removido
- [x] 5.2.4 Testes: revogar duas vezes, revogar expirado, revogar durante SSE (100% encerradas), revogar todos com 0 e com vários tokens, efeito imediato no pedido seguinte

### 5.3 Registros de acesso: listar e apagar `[A]`

Ref: contracts/gateway-local-http.md (`GET`/`DELETE .../access-records`); data-model.md AccessRecord; spec.md FR-014, FR-021, P8; checklists/security.md CHK036 (decidido em 1.9). Depende de 2.4, 3.4 e 5.1

- [x] 5.3.1 Implementar `GET /v1/gateway/tokens/{token_id}/access-records` com paginação, mais recentes primeiro, sem nenhum campo de conteúdo
- [x] 5.3.2 Implementar `DELETE .../access-records` idempotente, que apaga só os registros e não toca o token; tratar o que a decisão de 1.9 disser sobre registros sem token
- [x] 5.3.3 Testes: ordem e paginação, apagar duas vezes, token permanece depois de apagar, nenhum campo de conteúdo, `origin` só como IP válido ou nulo

---

## FASE 6 - Serviço de borda `artigo2md.gateway`

### 6.1 Configuração, esqueleto do app e guardas de borda `[A]`

Ref: contracts/gateway-external-http.md "Origem, `Host` e CORS" e "Códigos de erro"; research D5, D12; spec.md FR-001, FR-005, FR-025; plan.md "Project Structure" (`gateway/`); checklists/security.md CHK019, CHK026; resultado de 1.3 e de 1.9 (CHK056). Depende de 1.3 e 1.9

- [x] 6.1.1 Criar o pacote `src/artigo2md/gateway/` (`app.py`, `config.py`) sem nenhum import de `store`, `llm`, `asyncpg`, embeddings nem conversão, e com documentação automática desligada
- [x] 6.1.2 Implementar `config.py` com as variáveis `ARTIGO2MD_GATEWAY_*` (URL fixa da API, credencial interna, tempos limite, `ALLOWED_HOSTS`/`ALLOWED_ORIGINS`) e falha clara em português quando faltar a credencial interna
- [x] 6.1.3 Implementar as guardas: corpo máximo de 64 KiB e `Content-Type` JSON aplicados antes de qualquer outra checagem, regra de `Host` conforme 1.3, `Origin` recusado por padrão e CORS só para a lista, conforme 1.9
- [x] 6.1.4 Implementar o corpo de erro `{"error": {"code", "message"}}` com mensagens em português, 404/405 uniformes e `route_not_found` para rota inexistente
- [x] 6.1.5 Testes `tests/test_gateway_edge.py`: `Host` fora da regra, `Origin` com e sem lista, `OPTIONS`, corpo acima do máximo (413), `Content-Type` errado (415), rota inexistente, `/docs` e `/openapi.json` ausentes

### 6.2 Cliente da API (`upstream.py`) `[C]`

Ref: research D2 ("O gateway monta os cabeçalhos da chamada à API do zero"), D9; plan.md Riscos 7 e 10; checklists/security.md CHK016; resultado de 1.4. Depende de 1.4 e 6.1

- [x] 6.2.1 Implementar o cliente `httpx` com URL fixa da API (nenhuma URL vem do cliente), `Host` fixo `127.0.0.1`, cabeçalhos montados do zero (credencial interna, `X-Gateway-Token`, `X-Gateway-Origin`) e nunca repassando `Authorization`/`X-Gateway-*` do cliente
- [x] 6.2.2 Aplicar os tempos limite de 1.4 e a política de nova tentativa (só leituras; nunca `POST .../messages`)
- [x] 6.2.3 Mapear as respostas da API para os códigos que o cliente externo vê, conforme 1.1 (códigos internos nunca vazam)
- [x] 6.2.4 Testes `tests/test_gateway_upstream.py` com servidor falso (sem rede real): cabeçalhos exatos enviados, cabeçalhos do cliente descartados, SSRF impossível (nenhum campo do pedido altera destino), tempo limite e API fora do ar ⇒ `gateway_unavailable`

### 6.3 Projeção por lista de permissão (`projection.py`) `[C]`

Ref: research D9; contracts/gateway-external-http.md "Representações" (`Conversation`, `Message`, `Annotations`); spec.md FR-003, FR-006, SC-003; checklists/api.md CHK043. Depende de 1.1

- [x] 6.3.1 Implementar a projeção de `Conversation` e `Message` campo a campo, descartando tudo que não está na lista (modo, custo, propostas, ferramentas, caminhos de arquivo, Markdown completo)
- [x] 6.3.2 Implementar a projeção de `Annotations` e citações (documento, página ou "página desconhecida", trecho citado) sem arquivo original nem endereço de host
- [x] 6.3.3 Ignorar campo desconhecido e evento `proposal_created` (descartado e contado, sem conteúdo)
- [x] 6.3.4 Testes `tests/test_gateway_projection.py` campo a campo contra o contrato, incluindo campo novo da chat-engine que não pode vazar e conteúdo hostil nos trechos tratado como dado

### 6.4 Reescrita do SSE (`sse.py`) `[A]`

Ref: research D9; data-model.md ("SSE"); contracts/gateway-external-http.md `POST .../messages`; spec.md P6, US1; plan.md Riscos 10; resultado de 1.4. Depende de 1.4, 6.2 e 6.3

- [x] 6.4.1 Ler o fluxo da API quadro a quadro (`event:`/`data:`) e emitir só quadros que o gateway serializa a partir da projeção (nunca repasse de bytes); preservar o keep-alive de 15 s sem bufferizar
- [x] 6.4.2 Terminar em `message_final`; tratar ruptura antes dele conforme 1.4 e repassar os cabeçalhos de SSE decididos
- [x] 6.4.3 Fechar a conexão com a API quando o cliente externo desconecta (cancela a geração) e quando a API encerra por revogação
- [x] 6.4.4 Testes `tests/test_gateway_sse.py`: quadro injetado com quebra de linha em `data`, evento desconhecido, `proposal_created`, ruptura, desconexão do cliente cancela a geração, keep-alive

### 6.5 Limite por origem e proteção contra adivinhação (`origin_limiter.py`) `[A]`

Ref: research D5, D7; spec.md FR-019; plan.md Riscos 3; checklists/security.md CHK024; resultado de 1.3. Depende de 1.3 e 6.1

- [x] 6.5.1 Implementar o balde de recusas por origem (padrão 10 por 60 s, **[POLÍTICA — operador, dec-024]**) com LRU de `M` origens e balde global (10 vezes o limite), no algoritmo escolhido em 1.3
- [x] 6.5.2 Implementar a regra de não-bloqueio de quem apresenta token válido e a declaração da limitação de origem forjável (`CF-Connecting-IP` só informativo)
- [x] 6.5.3 Aplicar a decisão de 1.2 sobre `GET /health`
- [x] 6.5.4 Testes `tests/test_gateway_origin_limiter.py` (o nome `test_gateway_limits.py` já é da tarefa 3.3) com relógio injetável: adivinhação em rajada limitada, token válido nunca bloqueado, LRU descarta a origem mais antiga, balde global esgotado

### 6.6 Relator de registros de acesso (`reporter.py`) `[A]`

Ref: research D8; contracts/gateway-engine-http.md `access-records`; spec.md FR-020, FR-021, SC-008; resultado de 1.2 e 1.4. Depende de 1.2, 1.4 e 6.2

- [x] 6.6.1 Implementar a fila limitada de relatos (tamanho de 1.4), o envio em lote e o descarte com contagem, sem conteúdo, quando a fila enche
- [x] 6.6.2 Relatar só o que o gateway recusa sozinho (413, 415, `Host` malformado, `origin_not_allowed`, `route_not_found`, recusas por origem agregadas), com rota-modelo e `outcome` da lista fechada
- [x] 6.6.3 Garantir que falha do relato nunca derruba nem atrasa o pedido do cliente
- [x] 6.6.4 Testes `tests/test_gateway_reporter.py`: nenhum token, cabeçalho, corpo ou texto no relato, fila cheia, API fora do ar, lote acima do máximo dividido

### 6.7 Rotas externas do gateway `[C]`

Ref: contracts/gateway-external-http.md (`GET /health` e 4 rotas de conversa, "Ordem de decisão"); spec.md FR-002, FR-003, FR-007, FR-010, FR-011; checklists/api.md CHK040, CHK044, CHK048, CHK070. Depende de 1.1, 1.7, 6.1 a 6.6 e 4.3 a 4.5

- [x] 6.7.1 Implementar `GET /health` sem credencial, sem tocar API nem banco, conforme a decisão de 1.2
- [x] 6.7.2 Implementar `POST /v1/conversations`, `GET /v1/conversations/{id}` e `GET .../messages` repassando à API e projetando a resposta, com `extra="forbid"` e o código unificado em 1.1
- [x] 6.7.3 Implementar `POST /v1/conversations/{id}/messages` com o fluxo de `sse.py` e `Retry-After` conforme 1.7
- [x] 6.7.4 Garantir o 401 único para qualquer falha de credencial e que nenhuma outra rota existe (escrita, conversão, reprocessamento, gestão, download, cancelamento)
- [x] 6.7.5 Testes `tests/test_gateway_external.py`: conversa completa com citações (US1), 50 pedidos sem credencial válida recusados sem dado e sem chegar ao provedor (SC-001), token do app recusado (FR-004), rotas inexistentes

---

## FASE 7 - Stack: compose, credencial interna e túnel opcional

### 7.1 Serviço `gateway` no compose `[A]`

Ref: research D11; spec.md FR-001, FR-005, SC-009; checklists/security.md CHK019, CHK037; stack/compose.yaml. Depende de 6.7

- [x] 7.1.1 Adicionar o serviço `gateway` em `stack/compose.yaml` com a imagem da API e `command` próprio, sem porta publicada, `read_only`, `cap_drop: [ALL]`, `no-new-privileges` e usuário `10001`
- [x] 7.1.2 Passar ao `gateway` só o ambiente necessário (credencial interna e `ARTIGO2MD_GATEWAY_*`); nunca o token do app, a chave do LLM nem credenciais de banco
- [x] 7.1.3 Definir as redes: `gateway` alcança só a `api`; `api`, `postgres` e `rabbitmq` ficam fora da rede `edge`
- [x] 7.1.4 Testes `tests/test_gateway_stack_files.py` (leitura estática do compose, sem Docker): nenhuma porta publicada pelo gateway, ambiente sem segredos proibidos, flags de endurecimento, `127.0.0.1` nas portas existentes

### 7.2 `stack/up.sh`: gerar a credencial interna `[C]`

Ref: research D2, D10; stack/up.sh (geração do token do app, linhas citadas em D10); spec.md FR-004; plan.md Riscos 2. Depende de 7.1

- [x] 7.2.1 Gerar `ARTIGO2MD_GATEWAY_ENGINE_KEY` em `stack/up.sh` com a mesma técnica do token do app (32 bytes), distinta dele e com o comprimento mínimo de 16 caracteres
- [x] 7.2.2 Não sobrescrever uma credencial já existente em `stack/.env` e documentar a rotação (regenerar a variável e reiniciar os dois serviços)
- [x] 7.2.3 Garantir que `stack/.env` continua fora do versionamento e que a credencial nunca é impressa em log do script
- [x] 7.2.4 Teste estático em `tests/test_gateway_stack_files.py` do trecho do `up.sh` e do `.gitignore`; rodar o script só em projeto Compose isolado (nunca `up.sh` do repositório)

### 7.3 Perfil `tunnel` com `cloudflared` e rede `edge` `[A]`

Ref: research D1, D11; spec.md FR-022, FR-023, FR-024, SC-009, US6; plan.md Riscos 9; checklists/security.md CHK037, CHK038, CHK039 (decidido em 1.9); stack/THIRD_PARTY_LICENSES.md. Depende de 1.9 e 7.1

- [x] 7.3.1 Adicionar o serviço `cloudflared` em perfil `tunnel` (desligado por padrão), na rede `edge`, com destino único `http://gateway:8000`, sem acesso a `api`, `postgres` e `rabbitmq`
- [x] 7.3.2 Passar a credencial do túnel conforme a decisão de CHK039 (variável de ambiente ou arquivo), sempre fornecida pelo usuário, nunca versionada nem embutida em imagem
- [x] 7.3.3 Fixar a imagem por digest: consultar a fonte oficial na implementação, registrar o digest e a data da consulta e nunca inventar tag; sem fonte alcançável, registrar bloqueio humano (tag `2026.12.0` e digest do índice multi-arquitetura conferidos em 2026-12-09 pela coordenadora no Docker Hub e no cabeçalho `docker-content-digest`: resposta ao block-004, dec-064)
- [x] 7.3.4 Registrar o `cloudflared` (Apache-2.0, fonte de research D1) em `stack/THIRD_PARTY_LICENSES.md`
- [x] 7.3.5 Testes `tests/test_gateway_stack_files.py`: sem perfil nenhum `cloudflared` sobe e nenhuma porta fora de `127.0.0.1` (SC-009), com perfil a rede `edge` não alcança serviços internos e o destino é único
- [x] 7.3.6 Registrar que subir o túnel real (conta Cloudflare do usuário) é conferência manual do operador e não parte de `uv run pytest`

---

## FASE 8 - Contratos publicados, cobertura e provas de segurança

### 8.1 Publicar os contratos finais e o teste de cobertura `[A]`

Ref: spec.md FR-026, SC-010; contracts/gateway-external-http.md ("Cobertura"), contracts/gateway-engine-http.md, contracts/gateway-local-http.md; checklists/api.md CHK041, CHK042, CHK065, CHK066; tests/test_api_contract_coverage.py; research D12. Depende de 1.1 a 1.9 e 4.3 a 6.7

- [x] 8.1.1 Reconciliar os 3 contratos com o que foi implementado: tirar a marca "[PROPOSTA — a validar na implementação]" apenas do que foi validado por teste e registrar divergências em research.md
- [x] 8.1.2 Estender `tests/test_api_contract_coverage.py` para as 5 rotas internas e as 6 de gestão (rotas registradas × contrato)
- [x] 8.1.3 Criar o teste de cobertura rotas × contrato do app do gateway (5 rotas externas) e o teste da superfície negativa (nenhuma rota de escrita, conversão, gestão, download ou cancelamento no gateway nem nas rotas internas)
- [x] 8.1.4 Registrar no contrato externo a política de quebra e descontinuação decidida em 1.9 (CHK066) e a regra aditiva `/v1`
- [x] 8.1.5 Rodar `uv run pytest` e conferir a cobertura 100% rotas × contrato (SC-010)

### 8.2 Isolamento de import e só leitura `[C]`

Ref: spec.md FR-004, FR-005, FR-006, SC-003, SC-004; research D2 ("Prova" itens 1-5), D12 (lista de módulos proibidos); tests/test_api_isolation.py, tests/test_chat_isolation.py. Depende de 6.7 e 4.4

- [x] 8.2.1 Criar `tests/test_gateway_isolation.py`: `artigo2md.gateway` não importa `store`, `llm`, `asyncpg`, torch, sentence-transformers, transformers, docling nem pymupdf4llm; `convert`, `serve`, `doctor` e `worker` não importam o pacote do gateway
- [x] 8.2.2 Criar `tests/test_gateway_readonly.py`: 100% das conversas do gateway nascem `read_only` (SC-004), o campo `mode` é recusado, o gatilho do banco recusa conversa não `read_only`, nenhuma rota altera o modo
- [x] 8.2.3 Teste de SC-003 com instruções plantadas em trechos e texto do modelo afirmando que executou algo: zero propostas, zero ferramentas de proposta oferecidas, zero jobs
- [x] 8.2.4 Confirmar que o isolamento existente da API e da chat-engine continua verde e que a API não importa o pacote `artigo2md.gateway`

### 8.3 Testes de aceitação do quickstart `[A]`

Ref: quickstart.md (cenários 1 a 7); spec.md SC-001, SC-002, SC-005, SC-006, SC-007, SC-008; FR-027. Depende de 4.6, 5.3, 6.7 e 8.2

- [x] 8.3.1 Cobrir os cenários 1 e 2 do quickstart (US1 e US2) sem rede e sem Docker, com `fake_llm` e `fake_store`
- [x] 8.3.2 Cobrir os cenários 3 e 4 (US3 e US4): emitir/listar/revogar, teto, respostas sem custo calculado, limites de requisições e de gerações, concorrência
- [x] 8.3.3 Cobrir os cenários 5 e 6 (US5 e borda): registro sem conteúdo (marcadores únicos em tabelas, logs e saída padrão) e `Host`/`Origin`/corpo
- [x] 8.3.4 Rodar `uv run pytest` completo e confirmar que o guarda de rede (`tests/network_guard.py`) não detectou nenhuma chamada real

---

## FASE 9 - Integração opt-in e revisão de segurança

### 9.1 Roundtrip na stack isolada (`ARTIGO2MD_STACK=1`) `[A]`

Ref: quickstart.md 7.1 a 7.4; research D12; spec.md FR-027, SC-009; CLAUDE.md (regras de testes com Docker); tests/stack_isolation.py. Depende de 7.3 e 8.3

- [x] 9.1.1 Criar `tests/test_gateway_stack_integration.py` atrás de `ARTIGO2MD_STACK=1` e `ARTIGO2MD_DB_TESTS=1`, usando só um projeto Compose isolado `artigo2md-it-<hex>` (nunca `up.sh`/`down.sh` do repositório nem as portas da stack do usuário)
- [x] 9.1.2 Cobrir o roundtrip real: emitir token, criar conversa, perguntar com o provedor simulado, conferir o payload campo a campo contra o contrato (quickstart 7.4) e a ausência de portas publicadas fora de `127.0.0.1`
- [x] 9.1.3 Cobrir o perfil `tunnel` sem credencial real: sobe só com o perfil, falha com mensagem clara sem credencial e nunca chega a uma conta Cloudflare (ADAPTADA por instrução do operador na retomada da onda-014: o perfil `tunnel` NUNCA é subido nem contata a Cloudflare; coberta por `docker compose --profile tunnel config` em `tests/test_gateway_stack_files.py` e a recusa sem credencial foi observada com uma imagem substituta e o mesmo bloco de montagem, fora do repositório)
- [x] 9.1.4 Garantir limpeza do projeto isolado ao fim; conferência com Cloudflare real fica como roteiro manual do operador

### 9.2 Revisão de segurança do código `[C]`

Ref: skill owasp-security; plan.md Riscos 10; research D2 ("Limite do isolamento"); constitution Princípios I e V. Depende de 8.3

- [x] 9.2.1 Executar o gate `owasp-security` sobre o código novo (autorização por pedido, comparação de credencial, SSE, SSRF, exaustão, enumeração, logs, isolamento) e registrar o resumo na Decisão
- [x] 9.2.2 Para cada achado `confirmed` de severidade `critical`/`high`, verificar de forma independente (`security-finding-verifier`) antes de abrir bloqueio humano; os demais viram tarefas ou Decisões informativas
- [x] 9.2.3 Corrigir os achados aceitos com teste de regressão para cada um e reexecutar `uv run pytest` (dec-068: F2 corrigido com regressão; F1, F3 e F4 pendentes de política do operador, sem número inventado)

---

## FASE 10 - Fechamento

### 10.1 Documentação do repositório e gate final `[M]`

Ref: CLAUDE.md (mapa do repositório); plan.md "Project Structure" (última task); stack/THIRD_PARTY_LICENSES.md; spec.md FR-026, SC-010. Depende de todas as fases anteriores

- [x] 10.1.1 Acrescentar ao mapa do repositório em `CLAUDE.md` as entradas `gateway/` e `api/gateway/` (isolamento de imports, uso só pela imagem da API, testes com fakes)
- [x] 10.1.2 Atualizar `README.md`/docs da stack com o serviço `gateway`, o perfil `tunnel`, as variáveis `ARTIGO2MD_GATEWAY_*`, a rotação da credencial interna e o aviso de que o operador do túnel vê o conteúdo (Princípio I, Exceção B)
- [x] 10.1.3 Conferir que todos os itens dos checklists estão `[x]` ou com decisão registrada e que o quickstart reflete o implementado
- [x] 10.1.4 Rodar `uv run pytest` completo e conferir que está verde antes de qualquer commit; o app desktop não foi tocado, então `cargo test` e `npm test` não se aplicam

---

## Matriz de Dependencias

```mermaid
flowchart TD
    F1[Fase 1 - Requisitos e checklists]
    F2[Fase 2 - Migracao, modelos e repositorio]
    F3[Fase 3 - Plano de controle: logica pura]
    F4[Fase 4 - Rotas gateway-engine na API]
    F5[Fase 5 - Gestao local para o app]
    F6[Fase 6 - Servico de borda gateway]
    F7[Fase 7 - Stack: compose, credencial e tunel]
    F8[Fase 8 - Contratos, cobertura e provas]
    F9[Fase 9 - Integracao e seguranca]
    F10[Fase 10 - Fechamento]

    F1 --> F2
    F1 --> F3
    F2 --> F3
    F3 --> F4
    F3 --> F5
    F4 --> F6
    F1 --> F6
    F6 --> F7
    F4 --> F8
    F5 --> F8
    F6 --> F8
    F7 --> F9
    F8 --> F9
    F9 --> F10
```

## Resumo Quantitativo

| Fase | Tarefas | Subtarefas | Criticidade |
|------|---------|------------|-------------|
| 1 - Requisitos: gaps, ambiguidades e conflitos dos checklists | 9 | 47 | C/A/M |
| 2 - Fundação: migração, modelos, repositório e fake | 5 | 23 | A |
| 3 - Plano de controle: lógica pura | 5 | 22 | C/A |
| 4 - Plano de controle na API: rotas `gateway-engine` | 6 | 23 | C/A |
| 5 - Gestão local para o app | 3 | 11 | C/A |
| 6 - Serviço de borda `artigo2md.gateway` | 7 | 30 | C/A |
| 7 - Stack: compose, credencial interna e túnel | 3 | 14 | C/A |
| 8 - Contratos, cobertura e provas de segurança | 3 | 13 | C/A |
| 9 - Integração opt-in e revisão de segurança | 2 | 7 | C/A |
| 10 - Fechamento | 1 | 4 | M |
| **Total** | **44** | **194** | - |

## Escopo Coberto

| Item | Descricao | Fase |
|------|-----------|------|
| FR-001, FR-022 a FR-024, SC-009 | Serviço `gateway` só em loopback, perfil `tunnel` com `cloudflared` desligado por padrão, licença e digest | 7 |
| FR-002, FR-003, FR-006, SC-003, SC-004 | Rotas externas só de conversa, citações, projeção por lista de permissão, `read_only` em todas as camadas | 4, 6, 8 |
| FR-004, FR-005 | Credencial interna distinta do token do app, gateway sem token do app, sem chave do LLM, sem imports proibidos | 4, 6, 7, 8 |
| FR-007 a FR-009, SC-001 | Token externo (formato, hash, exibição única, escopo, validade, teto), 401 único | 3, 5, 6 |
| FR-010, FR-011, SC-002 | Escopo de projetos e isolamento entre tokens em todas as ferramentas de leitura | 1, 4, 8 |
| FR-012 a FR-014, SC-007 | Emitir, listar, revogar e revogar todos; encerramento das gerações | 5 |
| FR-015 a FR-018, SC-005 | Custo acumulado, teto, respostas sem custo calculado, gerações simultâneas | 3, 4 |
| FR-019, SC-006 | Limite de requisições por token e proteção contra adivinhação por origem | 3, 6 |
| FR-020, FR-021, SC-008 | Registro de acesso sem conteúdo, relato do gateway, coalescência e teto `R` | 1, 3, 4, 5, 6 |
| FR-025 | Guardas de corpo, `Host`, `Origin`/CORS e corpo de erro | 1, 6 |
| FR-026, SC-010 | Contratos publicados e cobertura rotas × contrato | 8 |
| FR-027 | Testes sem rede e sem Docker por padrão; integração opt-in em projeto Compose isolado | 2 a 9 |
| Checklists security e api | 11 gaps e 9 ambiguidades/conflitos viram tarefas de definição; 8 itens `{humano}` em UM bloqueio e na tarefa 1.9 | 1 |

## Escopo Excluido

| Item | Descricao | Motivo |
|------|-----------|--------|
| Interface do app para emitir tokens e ligar o túnel | Telas do app desktop e aviso "o operador do túnel vê o conteúdo" | Pertence à `desktop-sharing` (item 16 do roadmap); esta feature expõe só o contrato local |
| Escrita, conversão, propostas de ação e download pelo canal externo | Qualquer rota fora de criar conversa, ler a própria conversa e perguntar | FR-002 e FR-006: canal externo é só leitura; apagar conversa fica com o app (P7) |
| Autenticar toda a API ou segregar rede/porta das rotas sem autenticação | Mitigação estrutural do risco residual de gateway comprometido | Fora de escopo, recomendada ao operador (plan.md Riscos 6; decisão final em 1.9, CHK018) |
| Ledger de custo próprio | Manter o acumulado após apagar conversas | Duplicaria a fonte de verdade; limite conhecido registrado (plan.md Riscos 1) |
| Renovação periódica do teto, agendador e rotação automática de token | Teto acumulado sem renovação | P4 e "Decisões de infraestrutura" da spec |
| Criptografia em repouso e limite de tamanho do registro além de `R` | Hardening de dados em repouso | Fora de escopo como em `chat_*` (P8, `dec-063`) |
| Subir o túnel real com conta Cloudflare | Conferência de ponta a ponta com a nuvem | Conferência manual do operador; nenhum teste automatizado fala com a rede real |
| Alterações no app desktop | `cargo` e `npm` | A feature não toca `desktop/` |

## FASE 11 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 11.1 Registrar as recusas 422 que o próprio gateway decide `[A]`

Ref: task 6.7 (spec.md FR-020, SC-008; contracts/gateway-external-http.md "Registro de acesso" e "Validação estrutural no gateway") · tipo: `partial` · severidade: `MEDIUM`

FR-020 e o contrato externo ("Cada pedido recebido, aceito ou recusado, gera registro") exigem registro de toda recusa. Desde a dec-062 o gateway responde sozinho `422 validation_failed` (`project_id`/`content` ausente, `project_id` ou `conversation_id` fora de `1..2^63-1`, `limit`/`offset` fora da faixa), mas `src/artigo2md/gateway/routes.py` (`_out_of_range`, `_missing`) levanta sem `_report`, só os `400` são relatados; `validation_failed` não está em `REPORTABLE_OUTCOMES` de `src/artigo2md/gateway/reporter.py` nem de `src/artigo2md/api/gateway/records.py`, e `data-model.md` (tabela de `outcome`) e `contracts/gateway-engine-http.md` (`access-records`) dão `validation_failed` só com `source = api`.

- [x] 11.1.1 Relatar `422 validation_failed` em `src/artigo2md/gateway/routes.py` em todos os pontos de recusa 422 do gateway; incluir `validation_failed: {422}` nas listas fechadas de `src/artigo2md/gateway/reporter.py` e `src/artigo2md/api/gateway/records.py`
- [x] 11.1.2 Atualizar `data-model.md` (AccessRecord, `source` de `validation_failed`) e `contracts/gateway-engine-http.md` (`outcome` relatáveis de `access-records`), com testes que fixem o registro

<!-- converge-key: 3d61f1e66e5a -->

### 11.2 Rota de id com mais de 64 dígitos registrada como `unmatched` `[A]`

Ref: task 6.6 (spec.md FR-020; data-model.md AccessRecord `route`; contracts/gateway-external-http.md "conversation_id ... com mais de 64 dígitos ⇒ rota inexistente") · tipo: `contradicts` · severidade: `MEDIUM`

O roteador só aceita `conversation_id` de 1 a 64 dígitos (`_BoundedIdConvertor` em `src/artigo2md/gateway/routes.py`); acima disso a resposta é `404 route_not_found`. Mas `_ROUTE_PATTERNS` em `src/artigo2md/gateway/reporter.py` casa `[0-9]+` sem limite e grava `route = /v1/conversations/{conversation_id}` em vez de `unmatched`, que o data-model exige para rota inexistente.

- [x] 11.2.1 Limitar os padrões de `src/artigo2md/gateway/reporter.py` ao mesmo teto de dígitos do roteador (`MAX_ID_DIGITS`), com teste de 65 dígitos ⇒ `route = unmatched`

<!-- converge-key: a2f13783c6c5 -->

### 11.3 Corpo interno: valor fora da faixa ou ausente é `422`, não `400` `[C]`

Ref: task 4.3.1 (task 1.1.3, CHK050; contracts/gateway-external-http.md "Corpo malformado vs. valor inválido": "Regra única em todas as superfícies"; contracts/gateway-engine-http.md "Códigos de erro": mesmos códigos do contrato externo) · tipo: `contradicts` · severidade: `HIGH`

`parse_body` em `src/artigo2md/api/routes/gateway_engine.py` converte TODO `ValidationError` do pydantic em `400 invalid_request`; com isso `project_id` ausente/nulo ou fora de `1..2^63-1` (`GatewayConversationBody`) e `content` ausente (`MessageBody`) viram `400`, e o registro grava `invalid_request`. O contrato fixa `422 validation_failed` para campo conhecido fora da faixa ou obrigatório ausente; `400` só para formato (não-JSON, campo desconhecido, tipo errado). O teste `tests/test_api_gateway_engine_conversations.py` fixa hoje o comportamento divergente. Não alcançável pelo cliente externo (o gateway responde 422 antes), só pela superfície interna.

- [x] 11.3.1 Separar em `src/artigo2md/api/routes/gateway_engine.py` os erros de formato (400) dos de faixa/ausência (422), mesma regra de `access-records`, e ajustar os testes da superfície interna

<!-- converge-key: c2fe9b72e750 -->

### 11.4 Recusa de `conversation_id`/paginação na rota interna sem registro de acesso `[C]`

Ref: task 4.3.3 (contracts/gateway-engine-http.md: "Cada pedido que chega a uma rota com `X-Gateway-Token` gera registro de acesso com `source = api` (inclusive recusas reconhecidas)"; spec.md FR-020) · tipo: `contradicts` · severidade: `HIGH`

Em `src/artigo2md/api/routes/gateway_engine.py`, `conversation_id` (`Path(gt=0, le=MAX_ID)`) e `limit`/`offset` (`Query(ge/le)`) são validados pelo FastAPI antes do handler; `authenticate`/`accounted` não rodam e o pedido recusado não gera registro. O STATUS dessa recusa (400 em vez de 422) já é divergência registrada para revisão (dec-058) e NÃO é objeto desta tarefa: o que falta é o registro de acesso, sem mudar o status hoje devolvido.

- [x] 11.4.1 Validar `conversation_id`, `limit` e `offset` das rotas internas depois da autenticação do token, gravando o registro de acesso da recusa e mantendo o status atual (dec-058), com teste que fixe o registro

<!-- converge-key: 55a4a2518010 -->
