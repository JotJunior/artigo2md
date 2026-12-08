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
5. Emissão sem validade, validade no passado, sem projeto, projeto inexistente/arquivado, teto <= 0 → **Expected**: 422/400, nada criado.
6. Chamar `/v1/gateway/tokens` no gateway → **Expected**: 404. `revoke-all` com dois tokens ativos → **Expected**: ambos revogados.

## 4. Teto de custo, respostas sem custo calculado, limites (US4, FR-015 a FR-019, SC-005, SC-006)

1. Provedor falso com custo calculado conhecido, teto pequeno: perguntar até atingir → **Expected**: pergunta seguinte 403
   `gateway_cost_cap_reached`, zero chamadas ao provedor.
2. Respostas `unknown`/`unavailable`/`local_zero` → **Expected**: `computed_usd` não muda; `unpriced_responses` conta só as duas
   primeiras; ao atingir N (injetado no teste) → 403 `gateway_unpriced_limit_reached`, distinto do erro de teto.
3. Interromper a geração (desconexão do cliente) e conferir o estado de custo da mensagem → **Expected**: `cost_status = unavailable` e custo da chamada descartado (`cycle.py:305-306`); desconectar N vezes bloqueia o token com `gateway_unpriced_limit_reached`.
4. Mais pedidos que o limite na janela → **Expected**: excedentes 429 `gateway_rate_limited` com `Retry-After`; uso dentro do limite
   nunca recusado.
5. Concorrência: disparar pedidos simultâneos do mesmo token acima do limite de gerações e no limiar do teto → **Expected**: o
   limite de gerações nunca é excedido; soma dos custos aceitos excede o teto em no máximo o custo das gerações já em andamento.
6. Mesmo token de dois clientes → **Expected**: os limites valem para o token.

## 5. Registro de acesso sem conteúdo (US5, FR-020, FR-021, SC-008)

1. Pedidos aceitos e recusados (token inválido, expirado, revogado, fora do escopo, limite excedido, rota inexistente) →
   **Expected**: um registro por pedido (ou agregado por origem com `occurrences`), com instante, rota-modelo, status, `outcome`,
   `token_id` quando reconhecido.
2. Semear marcadores únicos em pergunta, resposta, trecho e token; procurar em `gateway_access_records`, logs e saída padrão →
   **Expected**: zero ocorrências.
3. Rajada de credencial inválida → **Expected**: serviço de pé, fila e baldes dentro dos limites (sem crescer), registro gravado.
4. `GET /v1/gateway/tokens/{id}/access-records` → **Expected**: mais recente primeiro, paginado, com `token.computed_usd`.

## 6. Borda atrás do túnel: `Host`, `Origin`, corpo (FR-025, research D5)

1. Pedidos válidos com `Host` = `127.0.0.1`, `localhost`, `gateway:8000` e hostname público fictício → **Expected**: aceitos.
2. `Host` duplicado ou malformado → **Expected**: 400 `invalid_request`.
3. Pedido com `Origin` → **Expected**: 403 `origin_not_allowed`; com a origem listada em `ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS` → aceito.
4. `Content-Type` diferente de JSON → 415; corpo acima do limite → 413; `/docs`, `/redoc`, `/openapi.json` → 404.
5. `CF-Connecting-IP` válido, inválido e ausente → **Expected**: `origin` registrado só quando for IP válido.

## 7. Compose e túnel (US6, FR-001, FR-022 a FR-024, SC-009) — sem subir nada

1. `docker compose config` sem perfil → **Expected**: serviço `gateway` presente, SEM `ports`; nenhum `cloudflared`; nenhuma porta
   publicada fora de `127.0.0.1`.
2. `docker compose --profile tunnel config` → **Expected**: `cloudflared` presente, na rede `edge` apenas, sem acesso a `postgres`,
   `rabbitmq` e `api`; `TUNNEL_TOKEN` vem de `${...}` do ambiente (sem valor no arquivo versionado).
3. `rg`/varredura do repositório e da imagem → **Expected**: nenhum token de túnel versionado, embutido ou em log.
4. Roundtrip real (opt-in `ARTIGO2MD_STACK=1`, projeto Compose isolado `artigo2md-it-<hex>`, nunca `stack/up.sh` do usuário):
   subir `postgres`, `rabbitmq`, `api`, `gateway` com LLM falso; emitir token; criar conversa e perguntar PELO gateway real;
   capturar o payload real e comparar o formato com `gateway-external-http.md` (campo a campo, incluindo ausência dos campos
   descartados) → **Expected**: igual ao contrato (cenário "Roundtrip End-to-End": não usa mock nem fixture).
5. Túnel real: NÃO é testado no repositório (exige conta e rede reais, Princípio I/IV); conferência manual do operador.
