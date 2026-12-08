# API Checklist: chat-gateway

**Purpose**: validar a qualidade dos requisitos de API do gateway externo do chat (contratos das três superfícies — externa, interna gateway → API e gestão local —, erros, autenticação por superfície, limites, SSE, paginação, versionamento e idempotência) — testa o que está escrito, não a implementação.
**Created**: 2026-12-08
**Feature**: [spec.md](../spec.md)

## Contratos e cobertura

- [x] CHK040 - Toda capacidade das FRs de superfície tem rota no contrato correspondente, e as contagens batem com o plan (5 rotas externas, 5 internas, 6 de gestão)? [Completude; Spec §FR-002, §FR-012, §FR-014; Plan §Technical Context "Scale/Scope"; contracts/gateway-external-http.md (`GET /health` e 4 rotas de conversa), contracts/gateway-engine-http.md (4 de conversa + `access-records`), contracts/gateway-local-http.md (6 rotas)] {auto}
- [x] CHK041 - A cobertura rotas registradas × contrato é requisito com teste, para a API e para o app do gateway? [Mensurabilidade; Spec §FR-026, SC-010; contracts/gateway-external-http.md "Cobertura"; contracts/gateway-engine-http.md e gateway-local-http.md (entram em `tests/test_api_contract_coverage.py`); research D12] {auto}
- [x] CHK042 - A convenção de nomes (inglês, `snake_case` no payload e no banco, `kebab-case` nos segmentos de caminho) está definida por camada? [Consistência; Spec §FR-026; Plan §Convenções de Borda] {auto}
- [x] CHK043 - As representações externas são definidas por lista de permissão, com os campos descartados em relação à chat-engine listados um a um e conferidos campo a campo em roundtrip real? [Completude; research D9; contracts/gateway-external-http.md "Representações" (`Conversation`, `Message`, `Annotations`); quickstart 1.3 e 7.4] {auto}
- [x] CHK044 - Todo corpo de entrada tem `extra="forbid"` e restrições por campo (obrigatoriedade, faixas, tamanho)? [Clareza; contracts/gateway-external-http.md `POST /v1/conversations` e `POST .../messages`; contracts/gateway-engine-http.md `POST /v1/gateway-engine/conversations` e `access-records`; contracts/gateway-local-http.md `POST /v1/gateway/tokens`] {auto}
- [ ] CHK045 - O formato aceito para `cost_cap_usd` ("decimal em texto") na entrada está especificado (casas decimais, notação, separador, valor máximo)? [Gap; contracts/gateway-local-http.md `POST /v1/gateway/tokens` e data-model `cost_cap_usd numeric > 0` só fixam "> 0"] {auto}
- [ ] CHK046 - Algum contrato expõe ao app a marca de conversa externa prometida em P2 ("à lista do app só aparecem identificadas como externas"), já que a `desktop-sharing` só poderá usar o que este contrato expõe? [Gap, Spec P2 e "Origem"; contracts/gateway-local-http.md não tem rota nem campo para isso; Plan §Project Structure só refatora `conversations.py` "sem mudar comportamento"] {auto}

## Erros e mensagens

- [x] CHK047 - Cada código novo tem status, mensagem em português e condição de uso, e os códigos reutilizados mantêm o significado da chat-engine? [Completude, Consistência; contracts/gateway-external-http.md "Códigos de erro"; contracts/gateway-engine-http.md "Códigos de erro"; contracts/gateway-local-http.md "Códigos de erro"] {auto}
- [x] CHK048 - A ordem de decisão de um pedido (a primeira checagem que falhar responde) está definida? [Clareza; contracts/gateway-external-http.md "Ordem de decisão"; contracts/gateway-engine-http.md `POST /v1/gateway-engine/conversations`] {auto}
- [ ] CHK049 - Está claro quais etapas da ordem de decisão valem para cada rota, em especial se teto de custo, limite sem custo calculado e limite de gerações bloqueiam criar conversa e ler as próprias conversas? [Ambiguity; Spec §FR-016 fala só em "antes de iniciar qualquer geração"; contracts/gateway-engine-http.md aplica "teto → `unpriced` → limite de gerações" à criação de conversa; a ordem de contracts/gateway-external-http.md é única para todas as rotas] {auto}
- [ ] CHK050 - O código para campo desconhecido no corpo é o mesmo em todas as rotas? [Conflict; contracts/gateway-external-http.md `POST /v1/conversations` responde `400 invalid_request` (como `chat-http.md`, "formato do corpo → 400"), mas contracts/gateway-engine-http.md `POST /v1/gateway-engine/access-records` responde `422 validation_failed`] {auto}
- [ ] CHK051 - Está definido quando `POST /v1/conversations` do gateway pode responder `404 not_found`, se o projeto inexistente "não é revelado" e recebe 403? [Ambiguity; contracts/gateway-external-http.md `POST /v1/conversations` lista `not_found` (404) e, na mesma frase, diz que o gateway só responde 403 para projeto fora do escopo; research D4] {auto}
- [ ] CHK052 - Está especificado o que o cliente externo recebe quando a API responde com códigos que só existem na superfície interna ou de infraestrutura (`gateway_engine_key_invalid` 401, `gateway_not_configured` 503, `database_unavailable`, `internal_error`)? [Gap; contracts/gateway-external-http.md define `gateway_unavailable` só para "API/banco inalcançável"; contracts/gateway-engine-http.md "Códigos de erro"] {auto}
- [x] CHK053 - As mensagens de erro são em português e citam só o nome do campo, sem valores sensíveis? [Clareza; constitution Princípio III; contracts/gateway-local-http.md "Códigos de erro"; contracts/gateway-external-http.md `POST .../messages` ("a recusa cita só o NOME do campo")] {auto}

## Autenticação e autorização por superfície

- [x] CHK054 - A matriz de credenciais por superfície (externa: token do gateway; interna: credencial interna + `X-Gateway-Token`; local: token do app) está definida, com a recusa cruzada de cada credencial nas outras superfícies? [Completude, Consistência; Spec §FR-004, US2 cenários 1-2, US3 cenário 5; seções "Autorização" dos três contratos; quickstart 2.1-2.3] {auto}
- [x] CHK055 - A política de `Origin` está definida por superfície e por método? [Cobertura; contracts/gateway-external-http.md "Origem" (qualquer `Origin` ⇒ 403, salvo lista); contracts/gateway-engine-http.md ("Rotas `POST` recusam qualquer `Origin`"); contracts/gateway-local-http.md (`GET` segue `OriginGuard`, `POST`/`DELETE` recusam)] {auto}
- [ ] CHK056 - Recusar por padrão todo cliente de navegador (US1 cita "um navegador ou um script"), deixando CORS e origens liberadas para a `desktop-sharing` ou para o operador, atende ao uso pretendido do produto? [Risco, Spec US1 e Edge Cases (`Origin`); research D5] {humano}

## Limites e `Retry-After`

- [x] CHK057 - A resposta ao limite está especificada (status 429, `Retry-After` em segundos inteiros, mensagem em português, códigos distintos para requisições e gerações) e tem critério mensurável? [Completude, Mensurabilidade; Spec §FR-018, §FR-019, SC-006; contracts/gateway-external-http.md `gateway_rate_limited` e `gateway_generation_limit`; research D7] {auto}
- [ ] CHK058 - O critério para enviar `Retry-After` em `gateway_generation_limit` ("quando houver estimativa") está definido? [Ambiguity; contracts/gateway-external-http.md "Códigos de erro"] {auto}
- [x] CHK059 - Está explícito que limites e teto valem por token, não por cliente, e que o estado em memória reinicia com a API? [Clareza; Spec Edge Cases ("Mesmo token usado de dois clientes"); quickstart 4.6; Plan §Technical Context "Constraints" e §Riscos 4] {auto}

## Streaming (SSE)

- [x] CHK060 - O fluxo SSE externo tem eventos, forma do quadro, keep-alive, evento final, desconexão e revogação definidos? [Completude; contracts/gateway-external-http.md `POST /v1/conversations/{conversation_id}/messages`; research D9; Spec P6] {auto}
- [ ] CHK061 - Está definido o que o cliente externo recebe quando o fluxo API → gateway se rompe antes de `message_final`, e quais cabeçalhos de resposta do SSE o gateway repassa? [Gap; contracts/gateway-external-http.md só diz "O fluxo termina em `message_final`" e só fixa `Content-Type`; `chat-http.md` cobre só falha do provedor (termina em `message_final`) e fixa `Cache-Control: no-cache` e `X-Accel-Buffering: no`] {auto}
- [ ] CHK062 - Há requisitos de tempo limite (conexão, leitura, fluxo ocioso) e de política de nova tentativa para as chamadas gateway → API, inclusive a regra de nunca repetir `POST .../messages`? [Gap; Plan §Technical Context "Performance Goals" cita só o keep-alive de 15 s; research D2 e D9 não definem tempos limite] {auto}

## Paginação, versionamento e compatibilidade

- [x] CHK063 - As listagens de mensagens e de registros de acesso têm paginação com limites de fonte e ordem definida? [Clareza; research D10 (`DEFAULT_PAGE`/`MAX_PAGE`, `conversations.py:39-41`); contracts/gateway-external-http.md `GET .../messages`; contracts/gateway-local-http.md `GET .../access-records` (mais recentes primeiro)] {auto}
- [ ] CHK064 - `GET /v1/gateway/tokens` tem paginação ou limite, ou um teto de tokens que o dispense? [Gap; contracts/gateway-local-http.md `GET /v1/gateway/tokens` devolve todos os tokens sem `limit`/`offset`; data-model não limita o número de tokens] {auto}
- [x] CHK065 - A regra de compatibilidade do contrato externo está definida (prefixo `/v1`, campo novo opcional é compatível, cliente ignora campo desconhecido)? [Consistência; contracts/gateway-external-http.md, parágrafo de convenções] {auto}
- [ ] CHK066 - Clientes externos que o dono não controla precisam de política de quebra e de descontinuação de versão (aviso, prazo, `/v2`) além da regra aditiva? [Gap, Risco; contracts/gateway-external-http.md não define] {humano}

## Gestão local, idempotência e representação

- [x] CHK067 - A idempotência está definida para cada operação que muda estado (revogar, revogar todos e apagar registros idempotentes; emitir não)? [Clareza; Spec "Decisões de infraestrutura" e §FR-013; contracts/gateway-local-http.md `revoke`, `revoke-all`, `DELETE .../access-records`, `POST /v1/gateway/tokens`] {auto}
- [x] CHK068 - A representação `GatewayToken` cobre todos os campos que FR-012 pede, sem o valor, com estado derivado e precedência revogado > expirado? [Completude; Spec §FR-012; contracts/gateway-local-http.md "Representação `GatewayToken`"; data-model "Estado derivado"] {auto}
- [ ] CHK069 - A representação permite ao app saber que um token está bloqueado por respostas sem custo calculado, se `state` só tem `active | expired | revoked` e o valor de N não é exposto? [Gap; contracts/gateway-local-http.md `GatewayToken` (`unpriced_responses` sem o limite configurado); Spec §FR-017] {auto}
- [x] CHK070 - O contrato de `GET /health` está definido (resposta, sem credencial, sem tocar API nem banco)? [Completude; Spec §FR-007; contracts/gateway-external-http.md `GET /health`] {auto}

## Dependências e premissas

- [x] CHK071 - As obrigações herdadas da chat-engine (`dec-062` e `dec-064`) estão mapeadas para FRs desta feature? [Rastreabilidade; Spec "Obrigações herdadas da `chat-engine`" → §FR-004 a §FR-006 e §FR-016 a §FR-019] {auto}
- [x] CHK072 - A estratégia de testes de contrato está definida sem rede e sem Docker por padrão, com roundtrip real opt-in em projeto Compose isolado comparando o payload ao contrato? [Cobertura; Spec §FR-027; research D12; quickstart 7.4] {auto}

## Notes

- Gate `requirement-coverage.sh` sobre `spec.md`: `requirements=27|covered=27|errors=0` (exit 0); nenhum item `[Gap]` adicional por FR sem cenário.
- Numeração contínua com `security.md` (CHK001-CHK039); este arquivo vai de CHK040 a CHK072.
- Itens `{auto}` já vêm resolvidos: `[x]` com a citação que prova, ou `[ ]` com `[Gap]`/`[Ambiguity]`/`[Conflict]` dizendo o que falta. Destino: `[Ambiguity]`/`[Conflict]` → `/clarify` (ou ajuste do contrato); `[Gap]` → `/create-tasks`.
- Itens `{humano}` ficam `[ ]` aguardando decisão do dono do produto antes de `/execute-task`.
- Todos os nomes de rota, campo e código citados vêm dos contratos desta feature, marcados lá como [PROPOSTA — a validar na implementação].
