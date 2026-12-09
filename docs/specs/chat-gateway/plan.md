# Implementation Plan: Gateway externo do chat (chat-gateway)

**Feature**: `chat-gateway` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

> Convenção (Constitution V): **[FONTE]** = lido de código, contrato ou documentação oficial (citado); **[PROPOSTA — a validar na
> implementação]** = decisão de projeto desta feature; **[POLÍTICA — operador, dec-024]** = valor sem fonte externa, decidido pelo operador como política.

## Summary

Entregar um serviço de borda separado da `project-api` (`artigo2md.gateway`, serviço `gateway` do compose) que expõe só a conversa
com o acervo ao canal externo, e um **plano de controle do gateway dentro da API** (tokens, escopo, validade, revogação, teto de
custo, limites, registro de acesso, gestão local para o app). O gateway não tem banco, token do app nem chave do LLM: chama a API
por rotas internas `/v1/gateway-engine/*`, aceitas só com uma **credencial interna distinta do token do app**, e cada chamada
carrega também o token externo do cliente, que a API valida a cada vez. Toda conversa nasce `read_only` (gatilho no banco), o que
mantém `propose_action` fora do alcance (research D2). O `cloudflared` (Apache-2.0, confirmado em fonte oficial, research D1)
entra como perfil opcional `tunnel` do compose, desligado por padrão, numa rede `edge` isolada. Decisões e provas em
[research.md](research.md); tabelas em [data-model.md](data-model.md); contratos em [contracts/](contracts/).

**Valores padrão de política** (`block-002` respondido, dec-024) **[POLÍTICA — operador, dec-024]**: N = 3 respostas sem custo
calculado (FR-017); 30 requisições por token por 60 s e 10 recusas por origem por 60 s (FR-019); balde global = 10 vezes o
limite por origem (100 por 60 s); `M` = 10 000 origens; `R` = 10 000 linhas sem token; 1 geração simultânea por token (FR-018) —
research D10. Sem fonte externa: são padrões configuráveis (`ARTIGO2MD_GATEWAY_*`); contratos e testes usam as variáveis.

## Technical Context

**Language/Version**: Python ≥ 3.10 (`pyproject.toml`, `requires-python`) [FONTE]
**Primary Dependencies**: FastAPI, uvicorn e httpx (já no grupo `api` de `pyproject.toml`, `[dependency-groups]`) mais biblioteca padrão
(`hashlib`, `hmac`, `secrets`, `ipaddress`). **Nenhuma dependência de código nova** (Princípio II). Único componente novo: imagem de
container `cloudflare/cloudflared` (Apache-2.0, research D1), opcional [FONTE]
**Storage**: Postgres da stack; migração nova `0007_gateway.sql` (4 tabelas) [PROPOSTA]; o gateway não acessa banco
**Testing**: `uv run pytest` sem rede e sem Docker por padrão; `tests/fake_store.py`, `tests/fake_llm.py`, `tests/network_guard.py`;
integração opt-in `ARTIGO2MD_STACK=1`/`ARTIGO2MD_DB_TESTS=1` em projeto Compose isolado (`tests/stack_isolation.py`) [FONTE: `CLAUDE.md`]
**Target Platform**: containers locais do Compose em `stack/` (macOS, Apple Silicon); túnel de saída opcional (Exceção B) [FONTE: `docs/briefing.md`, `docs/constitution.md`]
**Project Type**: web-service (serviço de borda novo + extensão do plano de controle da API existente)
**Performance Goals**: sem meta nova; o SSE repassa quadros sem bufferizar e preserva o keep-alive de 15 s (`live.py:33-34`) [FONTE]
**Constraints**: gateway sem token do app, sem chave do LLM, sem credencial de banco (FR-004, FR-005); nenhuma porta publicada no host;
nada de conteúdo, token ou cabeçalho em log nem registro (FR-021); um único processo da API (premissa herdada de `engine.py`); limites
de requisições em memória (reiniciam com a API)
**Scale/Scope**: uso pessoal/pequeno grupo; 5 rotas externas, 5 rotas internas, 6 rotas de gestão, 4 tabelas, 2 serviços de compose
(`gateway` sempre; `cloudflared` por perfil)

Nenhum `NEEDS CLARIFICATION` restante: os valores de política sem fonte externa foram decididos pelo operador (`block-002`, dec-024).

## Constitution Check

*GATE: passa antes do Phase 0; re-checado após o Phase 1 (abaixo).*

| Princípio | Status | Notas |
|-----------|--------|-------|
| I. Processamento local, com exceções declaradas | PASS | Só a Exceção B é usada. O gateway não publica porta no host; as portas já existentes de banco, fila e API seguem só em `127.0.0.1` (`stack/compose.yaml`) (SC-009: "zero portas publicadas fora de `127.0.0.1`"); túnel desligado por padrão (perfil `tunnel`); só o gateway é alcançável de fora e só por conversa `read_only`, sem escrita, conversão, gestão nem download (FR-002, FR-006); token emitido pelo app, só hash guardado, revogável, com escopo e validade (FR-008, FR-009); todo acesso registrado (FR-020). A parte do aviso "o operador do túnel vê o conteúdo" e do liga/desliga pelo app é da `desktop-sharing` (fronteira da spec); esta feature expõe só o que ela consome. Nenhum documento sai (projeção sem arquivo nem Markdown completo, D9). Nenhuma telemetria. |
| II. Dependências com licença permissiva | PASS | Nenhuma dependência de código nova. `cloudflared`: **Apache-2.0** confirmada em `https://github.com/cloudflare/cloudflared/blob/master/LICENSE` e na página do repositório (D1); roda sem modificação; entra só como imagem opcional. Pendência declarada: fixar tag/digest da imagem na implementação e registrar em `stack/THIRD_PARTY_LICENSES.md` (a documentação oficial usa `:latest`, não fixável). |
| III. Mensagens ao usuário em português | PASS | Todas as mensagens de erro novas e avisos em português (contratos); identificadores em inglês. |
| IV. Testes antes do commit | PASS | Cenários de [quickstart.md](quickstart.md) em `uv run pytest` sem rede nem Docker; integração com compose atrás de `ARTIGO2MD_STACK=1` em projeto isolado; o app desktop NÃO é tocado nesta feature (sem `cargo`/`npm`). |
| V. Veracidade de dados | PASS | Fatos citam arquivo e linha; rotas, campos, tabelas, variáveis e códigos novos marcados como proposta; valores sem fonte externa fixados só por decisão explícita do operador, marcados como política (D10, dec-024); o que a documentação do Cloudflare não diz (`Host` padrão, autoupdate em Docker, terminação TLS explícita) está declarado como não encontrado. |

**Re-check pós-design**: PASS. O design adiciona 1 serviço (`gateway`) e 1 rede (`edge`), ambos exigidos pela spec (FR-001, FR-022)
e pelo isolamento do túnel; reaproveita a imagem da API, as guardas existentes, o `ChatEngine` e o padrão de totais derivados.
Nenhuma violação a justificar (sem Complexity Tracking).

## Decisões principais (resumo; detalhe e alternativas em research.md)

| # | Decisão | Onde |
|---|---------|------|
| D1 | `cloudflared` Apache-2.0 confirmado; imagem `cloudflare/cloudflared` do Docker Hub, a fixar por digest na implementação | research D1 |
| D2 | Gateway fino + plano de controle na API; credencial interna ≠ token do app; token externo repassado a cada chamada; prova de que não reabre propostas | research D2 |
| D3 | Token `a2m_gw_` + 32 bytes base64url; só SHA-256 em banco | research D3 |
| D4 | Autorização por pedido; 401 único; 403 de projeto uniforme; 404 para conversa alheia | research D4 |
| D5 | `Host` não usado; sem CORS por padrão; `CF-Connecting-IP` só informativo | research D5 |
| D6 | Totais derivados na leitura; lock por token; N de FR-017 configurável; revogação cancela gerações | research D6 |
| D7 | Limites por token (API) e por origem com balde global (gateway), tudo limitado em memória | research D7 |
| D8 | Registro de acesso por pedido (agregado só nas recusas por origem), sem conteúdo | research D8 |
| D9 | Projeção por lista de permissão; SSE reescrito quadro a quadro | research D9 |
| D10 | Valores numéricos com e sem fonte; sem fonte externa ⇒ política decidida pelo operador (`block-002`, dec-024) | research D10 |
| D11 | Compose: `gateway` sem porta publicada; `cloudflared` em perfil `tunnel`, rede `edge`, token do túnel por arquivo (`TUNNEL_TOKEN_FILE`, dec-049) | research D11 |

## Convenções de Borda

Feature com 2+ camadas (cliente externo ↔ gateway ↔ API ↔ Postgres). Convenções herdadas e mantidas (fonte:
`docs/specs/chat-engine/contracts/chat-http.md`, texto de abertura, e `docs/specs/project-api/contracts/http-api.md`):

| Camada | Case style | Validação | Fonte da verdade |
|--------|------------|-----------|------------------|
| Colunas Postgres | snake_case | `CHECK`, FK, gatilho | `src/artigo2md/store/migrations/0007_gateway.sql` |
| Modelos do store (Python) | snake_case | dataclasses (`__post_init__`) | `src/artigo2md/store/models.py` |
| Payload API ↔ gateway ↔ cliente | snake_case | Pydantic `extra="forbid"` na entrada; serialização à mão na saída | `contracts/gateway-*.md` |
| Cabeçalhos novos | `X-Gateway-Token`, `X-Gateway-Origin` | formato conferido na API | `contracts/gateway-engine-http.md` |
| Caminhos e parâmetros | kebab-case nos segmentos novos (`gateway-engine`, `access-records`, `revoke-all`); query `limit`/`offset` | `Path`/`Query` do FastAPI | contratos |

**Mapper (DB ↔ DTO)**: `Store` (`repository.py`) devolve modelos de `models.py`; funções `*_to_json` na rota serializam à mão (padrão de
`api/chat/serialize.py`); sem ORM. **Projeção do gateway** (API → cliente externo): lista de permissão em
`src/artigo2md/gateway/projection.py`, testada campo a campo contra o contrato (roundtrip do quickstart, cenário 7.4).

## Project Structure

### Documentation (this feature)

```
docs/specs/chat-gateway/
├── spec.md
├── plan.md                          # este arquivo
├── research.md                      # Phase 0
├── data-model.md                    # Phase 1
├── quickstart.md                    # Phase 1
└── contracts/
    ├── gateway-external-http.md     # canal externo (serviço gateway)
    ├── gateway-engine-http.md       # rotas internas gateway → API (credencial interna)
    └── gateway-local-http.md        # gestão local para o app (token do app)
```

### Source Code (repository root)

Caminhos existentes verificados; os marcados `(novo)` serão criados.

```
src/artigo2md/
├── api/
│   ├── errors.py                    # + códigos gateway_* (editar)
│   ├── security.py                  # + require_gateway_engine (editar; sem tocar _authorize_assistant)
│   ├── settings.py                  # + leitura de ARTIGO2MD_GATEWAY_* (editar)
│   ├── deps.py                      # + serviço do plano de controle em Services (editar)
│   ├── routes/
│   │   ├── __init__.py              # incluir os dois roteadores novos (editar)
│   │   ├── conversations.py         # extrair função compartilhada de post_message, sem mudar comportamento; e acrescentar o campo aditivo `gateway_token_id` à representação `Conversation` do app (editar; tarefa 1.8)
│   │   ├── gateway_admin.py         # (novo) /v1/gateway/*, token do app
│   │   └── gateway_engine.py        # (novo) /v1/gateway-engine/*, credencial interna
│   └── gateway/                     # (novo) plano de controle: tokens.py, usage.py, limits.py, records.py, service.py
├── gateway/                         # (novo) serviço de borda: app.py, config.py, upstream.py, sse.py, projection.py,
│                                    #        origin_limiter.py, reporter.py (nenhum import de store/llm/asyncpg)
└── store/
    ├── models.py                    # + GatewayToken, GatewayAccessRecord (editar)
    ├── repository.py                # + operações de token, escopo, conversa externa, uso, registro (editar)
    └── migrations/0007_gateway.sql  # (novo)
stack/
├── compose.yaml                     # + serviço gateway, rede edge, perfil tunnel com cloudflared (editar)
├── up.sh                            # + gerar ARTIGO2MD_GATEWAY_ENGINE_KEY (editar)
└── THIRD_PARTY_LICENSES.md          # + cloudflared (editar)
tests/                               # (novos) test_gateway_*.py: isolation, contract_coverage, auth, scope, readonly,
                                     #   tokens, cost, limits, access_records, projection, sse, edge, stack_files;
                                     #   integração opt-in test_gateway_stack_integration.py
docs/specs/chat-gateway/             # esta pasta
CLAUDE.md                            # + entradas `gateway/` e `api/gateway/` no mapa do repositório (editar, na última task)
```

**Structure Decision**: gateway como pacote Python separado (`artigo2md.gateway`) na mesma imagem da API, com `command` próprio no
compose; reaproveita as dependências do grupo `api` e o `Dockerfile` existente (sem imagem nova, sem dependência nova). O
plano de controle fica dentro da API porque é lá que estão o banco, o `ChatEngine` e o token do app.

## Riscos e pontos de atenção (para checklist, owasp-security e create-tasks)

1. **Apagar conversa reduz o custo acumulado calculado** (conversas de token somem por cascata). Mitigação desta feature: nenhuma
   rota externa apaga; o app pode. Alternativa (ledger de custo próprio) rejeitada por duplicar fonte de verdade; o operador não fez
   objeção (`block-002`, dec-024); a registrar também para a `desktop-sharing` avisar. **Efeito também em `unpriced_responses` (FR-017)**: apagar conversas reduz a contagem de respostas sem custo calculado, não só o custo; é o caminho de recuperação junto de reemitir token (tarefa 1.6, dec-041, CHK007; `gateway-local-http.md`, `blocked_reason`).
2. **Credencial interna vazada**: sozinha não abre as rotas internas (falta token externo válido) e, nelas, só alcança conversas `read_only`; NÃO protege as demais rotas da API, que não têm autenticação (research D2, "Limite do isolamento"); rotação:
   regenerar a variável em `stack/.env` e reiniciar os dois serviços (rotação automática é N/A, spec).
3. **Cabeçalhos de origem forjáveis dentro da rede do compose**: informativo; limite por origem tem balde global de reserva (D5, D7).
4. **Limites em memória** reiniciam com a API; **lock por token** pressupõe API de um único processo (premissa existente).
5. **Custo `unavailable` por desconexão** (fato: `cycle.py:305-306`; research D6): toda geração cancelada fica `unavailable` e o gasto real
   dela não entra no acumulado; a regra FR-017 é o que impede gasto sem limite por abortos propositais, e um cliente legítimo que
   desconecta N vezes é bloqueado; o padrão N = 3 foi decidido pelo operador ciente disso (`block-002`, dec-024). O app vê o bloqueio por `blocked_reason` e `unpriced_limit` na representação `GatewayToken` (tarefa 1.6, CHK069); reabilitar = reemitir token ou apagar conversas do token.
6. **Gateway comprometido alcança as rotas sem autenticação da API** (achado de segurança medium, research D2, "Limite do
   isolamento"): só `/v1/conversations` e `/v1/assistant` exigem o token do app; as demais rotas confiam no loopback. Sem rota que execute
   código no gateway e sem URL vinda do cliente, o cenário exige uma vulnerabilidade no próprio gateway; a mitigação estrutural
   (autenticar toda a API ou segregar rota/porta) fica fora desta feature e é recomendada ao operador. **Aceito pelo operador (tarefa 1.9.4, CHK018, dec-045)** e registrado no roadmap como pendência estrutural.
7. **`Host` da chamada gateway → API**: fixo em `127.0.0.1` por causa do `HostGuard` da API (research D2).
8. **Interpretação de FR-007** ("sem contatar o motor") e **desvio controlado de FR-020/SC-008** (registro agregado por origem
   bloqueada): explicitados em research D2 e D8; o operador não fez objeção a eles nem ao caminho gateway fino + plano de controle
   na API (research D2) (`block-002`, dec-024).
9. **Imagem do `cloudflared`**: tag/digest e consulta ao Docker Hub ficam para a implementação (D1); a documentação oficial lida não
   define o `Host` padrão entregue à origem nem afirma a terminação TLS (D5): o gateway não depende de nenhum dos dois. **Aceito pelo operador (tarefa 1.9.5, CHK031, dec-047)**: confidencialidade em trânsito depende da borda Cloudflare; trecho `cloudflared` → gateway em HTTP na rede `edge`; aviso explícito na tela do desktop. Token do túnel por `TUNNEL_TOKEN_FILE` (CHK039, dec-049).
10. **Marca de conversa externa no app** (tarefa 1.8, dec-043, CHK046): `Conversation` do app ganha `gateway_token_id` (derivado por junção com
   `gateway_conversations`; `null` para conversa do app), emenda aditiva em `chat-http.md` (a emenda em `docs/specs/chat-engine/contracts/chat-http.md` é aplicada junto da implementação, tarefa 4.2.2: o teste `tests/test_api_chat_contract.py` exige que todo campo do contrato seja observado, então antecipar o campo no contrato quebraria a suíte); a projeção do gateway a descarta. Risco: a
   leitura e a listagem do chat-engine passam a juntar uma tabela; o app continua podendo perguntar e apagar em conversa externa (apagar
   reduz custo e contagem, Risco 1).
12. **Sem limite global de gerações nem de tokens ativos** (tarefa 1.9.3, CHK025, dec-046): risco aceito pelo operador; vários tokens podem
   esgotar a chave do LLM e a máquina juntos.
13. **IP de origem de terceiros** (tarefa 1.9.6, CHK036, dec-048): dado pessoal com retenção limitada por teto `R` (sem token) e por
   apagamento manual por token; sem apagamento manual das linhas sem token nesta feature.
11. **Superfície OWASP para o gate de segurança**: token em cabeçalho (nunca em URL), comparação de credencial interna em tempo
   constante, SSE (injeção de quadro: o gateway só emite quadros que ele mesmo serializa), SSRF (o gateway só fala com a URL fixa da
   API; nenhuma URL vem do cliente), exaustão (limites, corpo máximo, fila limitada), enumeração (401/403/404 uniformes), logs sem
   conteúdo, isolamento por teste de import (FR-005).

## Artefatos

| Arquivo | Status |
|---------|--------|
| docs/specs/chat-gateway/plan.md | Criado |
| docs/specs/chat-gateway/research.md | Criado |
| docs/specs/chat-gateway/data-model.md | Criado |
| docs/specs/chat-gateway/contracts/gateway-external-http.md | Criado |
| docs/specs/chat-gateway/contracts/gateway-engine-http.md | Criado |
| docs/specs/chat-gateway/contracts/gateway-local-http.md | Criado |
| docs/specs/chat-gateway/quickstart.md | Criado |
