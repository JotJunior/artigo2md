# Quickstart / Cenários de teste: chat-gateway

**Feature**: `chat-gateway` | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

Cenários de verificação, em ordem de risco. Salvo onde indicado, rodam sem rede real e sem Docker (`uv run pytest`, FR-027): API
e gateway montados em processo com store falso (padrão de `tests/test_chat_read_tools.py`, `World`), provedor de LLM falso
(`tests/fake_llm.py`) e guarda de rede (`tests/network_guard.py`). Nomes de rotas e campos: contratos desta pasta
(**[PROPOSTA — a validar na implementação]**). Valores numéricos de limites: os configurados NO TESTE (o teste os injeta; não
dependem dos padrões de política de research D10).

## 1. Conversar com projeto autorizado e receber citações (US1, FR-001 a FR-003, FR-010)

1. Semear token válido com o projeto A no escopo, projeto A com documentos indexados e provedor falso respondendo com `[ref:1]`.
2. `POST /v1/conversations` `{"project_id": A}` → **Expected**: 201, `mode = read_only`.
3. `POST .../messages` `{"content": "..."}` → **Expected**: SSE com `message_started`, `text_delta`..., `message_final`; citações com
   `document_name`, página (ou `page_kind = unknown`) e `text`; nenhum campo `provider`, `model`, `usage`, `cost`, `proposals`,
   `project_id`/`document_id` de `passage`; nenhuma chave de caminho de arquivo nem URL de download em nenhum quadro.
4. `GET .../messages` → **Expected**: mensagens na ordem, com as mesmas citações.
5. Erro: `POST /v1/conversations` com projeto B (fora do escopo, existente ou não) e com `project_id` ausente/nulo → **Expected**:
   403 `gateway_project_not_allowed` (B) e 422 (ausente); nenhuma conversa criada.
6. Erro: outro token lê/pergunta na conversa → **Expected**: 404 `not_found`, igual a conversa inexistente (SC-002).
7. Erro: `POST /v1/conversations` com `project_id` de projeto inexistente e de projeto excluído depois da emissão → **Expected**: 403
   `gateway_project_not_allowed` com corpo idêntico ao de projeto fora do escopo; nunca 404 (tarefa 1.1, CHK051).
8. Campo desconhecido no corpo (`mode`, `foo`) em `POST /v1/conversations` e em `POST .../messages` → **Expected**: 400
   `invalid_request`; `project_id` ausente ou `content` vazio → 422 `validation_failed` citando só o nome do campo (CHK050).
9. Conversa criada pelo gateway, lida pelo app em `GET /v1/conversations` e `GET /v1/conversations/{id}` → **Expected**: `gateway_token_id` = id do token; conversa
   criada pelo app → `null`; a mesma conversa lida pelo gateway NÃO traz o campo (CHK046).
10. Token com teto de custo atingido (cenário 4.1): `POST /v1/conversations`, `GET /v1/conversations/{id}` e `GET .../messages` das
   próprias conversas → **Expected**: seguem respondendo 2xx, zero chamadas ao provedor; só `POST .../messages` recebe 403 (CHK049).
11. Escopo das ferramentas de leitura (SC-002, CHK009): conversa do token com o projeto A; provedor falso chama `search_passages` e
    `get_collection_stats` com `project_id` do projeto B, e `get_neighbor_passage` com `ref` de uma conversa do projeto B →
    **Expected**: `out_of_scope` nas duas primeiras e `invalid_arguments` na terceira; nenhum trecho, número ou nome do projeto B no
    resultado nem na resposta; sem `project_id`, `get_collection_stats` devolve só o projeto A.

## 2. Só leitura e credenciais separadas (US2, SC-001, SC-003, SC-004)

1. Token do app no gateway → **Expected**: 401 `gateway_token_invalid` (mesmo corpo de token desconhecido).
2. Token do gateway nas rotas da API (`/v1/conversations`, `/v1/gateway/tokens`) → **Expected**: 401 `app_token_invalid`.
3. Credencial interna nas rotas EXISTENTES que exigem o token do app (enumerar `app.routes` por dependência `require_assistant_read`/`require_assistant_write`: `/v1/conversations/**` e `/v1/assistant/**`) → **Expected**: 401, nunca 2xx. Teste complementar: um conjunto fixo e revisado das rotas sem autenticação, para que uma rota nova nunca fique sem classificação.
4. Provedor falso instruído a chamar `propose_action`, e trecho com instruções plantadas pedindo conversão → **Expected**: ferramenta
   de proposta não oferecida ao modelo, chamada forçada devolve `not_allowed`, zero linhas em `chat_proposals`, zero jobs.
5. No gateway, chamar `PUT/DELETE/PATCH` e rotas de escrita, conversão, gestão, download, proposta, cancelar e apagar (e as da
   `project-api`) → **Expected**: 404 `not_found` (SC-003).
6. Corpo de `POST /v1/conversations` com `mode` → **Expected**: 400; toda conversa criada pelo gateway está `read_only`; inserir
   em `gateway_conversations` uma conversa `full` (teste de store, `ARTIGO2MD_DB_TESTS=1`) → **Expected**: gatilho recusa.
7. Cinquenta ou mais pedidos sem credencial válida (ausente, malformada, desconhecida, expirada, revogada, token do app) →
   **Expected**: 100% recusados, zero dado de conversa, zero chamada ao provedor (SC-001).

## 3. Emitir, listar, revogar (US3, FR-008 a FR-014)

1. Com o token do app, `POST /v1/gateway/tokens` (2 projetos, validade futura, teto) → **Expected**: 201 com `token` uma única vez.
2. `GET /v1/gateway/tokens` → **Expected**: sem o valor; `state = active`, `computed_usd = "0"`.
3. Inspecionar tabelas e `caplog` → **Expected**: só o hash (32 bytes) existe; o valor não aparece em lugar algum (SC-008).
4. Usar o token no gateway → **Expected**: aceito. `POST .../revoke` → **Expected**: próximo pedido 401; geração em andamento
   encerrada e mensagem `interrupted` (SC-007). Revogar de novo → **Expected**: 200 sem efeito novo.
5. `cost_cap_usd` `"5"`, `"5.25"`, `"0.000001"` → aceitos; `"0"`, `"0.00"`, `"-1"`, `"1e2"`, `".5"`, `"1,5"`, `"1.1234567"`, `" 5"`, `"NaN"` e acima do máximo
   configurado → 422 `validation_failed` citando só o nome do campo; número JSON (`5`) → 400 `invalid_request`; resposta no formato decimal sem expoente (CHK045).
   Listagem: com 3 tokens, `limit=2` devolve os 2 mais recentes e `offset=2` o terceiro; `limit=0`, `limit=501`, `offset=-1` → 422 (CHK064).
6. Limites superiores (CHK005): `expires_at` em 91 dias e `cost_cap_usd` acima do máximo configurado → 422 `validation_failed` citando só o nome do campo;
   exatamente no máximo (90 dias, teto máximo) → 201; os testes injetam os próprios máximos (`ARTIGO2MD_GATEWAY_MAX_*`).
7. Emissão sem validade, validade no passado, sem projeto, projeto inexistente/arquivado, teto <= 0 → **Expected**: 422/400, nada criado.
8. Token com teto atingido e token com N respostas sem custo calculado → **Expected**: `GET /v1/gateway/tokens` mostra `state = active` e
   `blocked_reason = cost_cap_reached` / `unpriced_limit_reached` (teto vence se os dois), `unpriced_limit` igual à configuração; token
   revogado ou expirado → `blocked_reason = null`. Apagar as conversas do token pelo app → `unpriced_responses = 0`,
   `computed_usd = "0"`, `blocked_reason = null` e nova pergunta aceita (CHK007, CHK069).
9. Chamar `/v1/gateway/tokens` no gateway → **Expected**: 404. `revoke-all` com dois tokens ativos → **Expected**: ambos revogados.

## 4. Teto de custo, respostas sem custo calculado, limites (US4, FR-015 a FR-019, SC-005, SC-006)

1. Provedor falso com custo calculado conhecido, teto pequeno: perguntar até atingir → **Expected**: pergunta seguinte 403
   `gateway_cost_cap_reached`, zero chamadas ao provedor.
2. Respostas `unknown`/`unavailable`/`local_zero` → **Expected**: `computed_usd` não muda; `unpriced_responses` conta só as duas
   primeiras; ao atingir N (injetado no teste) → 403 `gateway_unpriced_limit_reached`, distinto do erro de teto.
3. Interromper a geração (desconexão do cliente) e conferir o estado de custo da mensagem → **Expected**: `cost_status = unavailable` e custo da chamada descartado (`cycle.py:305-306`); desconectar N vezes bloqueia o token com `gateway_unpriced_limit_reached`.
4. Mais pedidos que o limite na janela → **Expected**: excedentes 429 `gateway_rate_limited` com `Retry-After`; uso dentro do limite
   nunca recusado.
5. Concorrência: disparar pedidos simultâneos do mesmo token acima do limite de gerações e no limiar do teto → **Expected**: o
   limite de gerações nunca é excedido; soma dos custos aceitos excede o teto em no máximo o custo das gerações já em andamento. A recusa por limite de gerações é 429 `gateway_generation_limit` SEM cabeçalho `Retry-After` (CHK058).
6. Mesmo token de dois clientes → **Expected**: os limites valem para o token.
7. A API (fake) responde `401 gateway_engine_key_invalid`, `503 gateway_not_configured`, `503 database_unavailable`, `500 internal_error`,
   um código desconhecido e fica inalcançável → **Expected**: o cliente externo recebe sempre `503 gateway_unavailable` com a mesma
   mensagem fixa, sem nenhum código nem texto interno; o registro local grava `outcome = unavailable` sem conteúdo (CHK052).
8. Fluxo SSE com a API (fake) caindo depois de `message_started`, fechando sem `message_final` e ficando em silêncio acima do tempo ocioso →
   **Expected**: o cliente recebe um único quadro `error` (`gateway_unavailable`, mensagem fixa) e a conexão encerra; a mensagem fica
   `interrupted` e `GET .../messages` a mostra; cabeçalhos `Content-Type: text/event-stream`, `Cache-Control: no-cache`, `X-Accel-Buffering: no` (CHK061).
9. Tempo limite de conexão/leitura da API e nova tentativa: `GET` com conexão recusada na 1ª tentativa → repetido uma vez; `POST .../messages`
   com conexão recusada → nunca repetido (uma só chamada contada no fake) (CHK062).
10. Fila de relatos cheia (API fora do ar, mais de 1000 recusas) → **Expected**: fila no limite, descartes contados, nenhum conteúdo nos logs; lotes de no máximo 100 (CHK027).

## 5. Registro de acesso sem conteúdo (US5, FR-020, FR-021, SC-008)

1. Pedidos aceitos e recusados (token inválido, expirado, revogado, fora do escopo, limite excedido, rota inexistente) →
   **Expected**: um registro por pedido (ou agregado por origem com `occurrences`), com instante, rota-modelo, status, `outcome`,
   `token_id` quando reconhecido.
2. Semear marcadores únicos em pergunta, resposta, trecho e token; procurar em `gateway_access_records`, logs e saída padrão →
   **Expected**: zero ocorrências.
3. Rajada de credencial inválida → **Expected**: serviço de pé, fila e baldes dentro dos limites (sem crescer), registro gravado.
4. Pedidos recusados pelo gateway sozinho (`Host` malformado, `Content-Type` não JSON, corpo acima do limite, `Origin` não listado, rota e
   método inexistentes) e pela API (400, 409 `conversation_busy`/`project_archived`, 422, 503 `assistant_unavailable`) →
   **Expected**: cada um gera registro com o `outcome` da tabela de `data-model.md` e `source` correto, sem duplicata entre `api` e `gateway`.
5. `GET /health` repetido → **Expected**: 200, nenhum registro de acesso, nenhuma chamada à API ou ao banco, e nenhum consumo do limite de recusas da origem.
6. `GET /v1/gateway/tokens/{id}/access-records` → **Expected**: mais recente primeiro, paginado, com `token.computed_usd`.

## 6. Borda atrás do túnel: `Host`, `Origin`, corpo (FR-025, research D5)

1. Pedidos válidos com `Host` = `127.0.0.1`, `localhost`, `gateway:8000` e hostname público fictício → **Expected**: aceitos.
   Janela: `L+1` pedidos em menos de `W` s → o último 429 com `Retry-After` = `ceil(mais antigo + W - agora)` (>= 1); `L` pedidos no fim de uma janela e `L` no começo da seguinte (fronteira) → a segunda rajada é recusada (sem 2L, CHK023).
2. `Host` ausente, duplicado ou malformado → **Expected**: 400 `invalid_request`, registrado com `outcome = invalid_request`, `source = gateway`.
3. Pedido com `Origin` → **Expected**: 403 `origin_not_allowed`; com a origem listada em `ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS` → aceito.
   Com a lista preenchida: `OPTIONS` pré-voo de origem listada → 204 com os cabeçalhos do contrato (sem `Allow-Credentials`, sem `*`); de origem não listada → 403; `OPTIONS` sem `Origin` → 404; pré-voo não consome o limite do token (CHK029).
4. `Content-Type` diferente de JSON → 415; corpo acima do limite → 413; `/docs`, `/redoc`, `/openapi.json` → 404.
5. `CF-Connecting-IP` válido, inválido e ausente → **Expected**: `origin` registrado só quando for IP válido.

## 7. Compose e túnel (US6, FR-001, FR-022 a FR-024, SC-009) — sem subir nada

1. `docker compose config` sem perfil → **Expected**: serviço `gateway` presente, SEM `ports`; nenhum `cloudflared`; nenhuma porta
   publicada fora de `127.0.0.1`.
2. `docker compose --profile tunnel config` → **Expected**: `cloudflared` presente, na rede `edge` apenas, sem acesso a `postgres`,
   `rabbitmq` e `api`; o token do túnel vem por arquivo (`TUNNEL_TOKEN_FILE`) montado SOMENTE LEITURA de caminho fora do git; nenhuma variável `TUNNEL_TOKEN` com valor e nenhum `--token` na linha de comando; nenhum valor no arquivo versionado (CHK039). Implementado (tarefa 7.3): a origem no host é `ARTIGO2MD_TUNNEL_TOKEN_FILE` [PROPOSTA — nome nosso, sem fonte externa], montada em `/run/secrets/tunnel_token`; a imagem é `cloudflare/cloudflared:2026.12.0@sha256:cfe98613e211b393c5dd7dfd7adc4d302a16d87d7601b5f193edf343cc1e0254` (conferida em 2026-12-09, dec-064). Coberto por `tests/test_gateway_stack_files.py`, sem subir nada.
3. `rg`/varredura do repositório e da imagem → **Expected**: nenhum token de túnel versionado, embutido ou em log.
4. Roundtrip real (opt-in `ARTIGO2MD_STACK=1`, projeto Compose isolado `artigo2md-it-<hex>`, nunca `stack/up.sh` do usuário):
   subir `postgres`, `rabbitmq`, `api`, `gateway` com LLM falso; emitir token; criar conversa e perguntar PELO gateway real;
   capturar o payload real e comparar o formato com `gateway-external-http.md` (campo a campo, incluindo ausência dos campos
   descartados) → **Expected**: igual ao contrato (cenário "Roundtrip End-to-End": não usa mock nem fixture). Como o gateway não publica porta, o cliente externo do teste é um `python` executado DENTRO do contêiner do gateway (`docker compose exec`), com o token por stdin: `tests/test_gateway_stack_integration.py` (`ARTIGO2MD_STACK=1` e `ARTIGO2MD_DB_TESTS=1`); o provedor é um Ollama falso no host e o perfil `tunnel` NUNCA sobe aqui.
5. Túnel real: NÃO é testado no repositório (exige conta e rede reais, Princípio I/IV); conferência manual do operador.
