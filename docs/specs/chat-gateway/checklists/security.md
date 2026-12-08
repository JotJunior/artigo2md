# Security Checklist: chat-gateway

**Purpose**: validar a qualidade dos requisitos de segurança do gateway externo do chat (tokens, credencial interna, escopo, só leitura, limites, registro de acesso, borda e túnel) — testa o que está escrito em spec, plan, research, data-model, quickstart e contratos, não a implementação.
**Created**: 2026-12-08
**Feature**: [spec.md](../spec.md)

## Tokens externos: geração, transporte, armazenamento, validade e revogação

- [x] CHK001 - O formato, a entropia, a geração e o transporte do token externo estão especificados com fonte (tamanho, prefixo, expressão de formato, só em cabeçalho, nunca em URL, exatamente um cabeçalho `Authorization`)? [Completude, Clareza; research D3 e D10 (32 bytes, `stack/up.sh:195`); contracts/gateway-external-http.md "Autorização"; Plan §Riscos 10] {auto}
- [x] CHK002 - O requisito "só o hash, valor exibido uma única vez" está escrito de forma consistente em spec, research, modelo de dados e contrato de emissão? [Consistência; Spec §FR-008 e P5; research D3; data-model `gateway_tokens.token_hash` (`octet_length = 32`); contracts/gateway-local-http.md `POST /v1/gateway/tokens`] {auto}
- [x] CHK003 - A proibição de gravar o valor (ou prefixo) do token em log, registro de acesso, mensagem de erro e listagem está explícita em todas as superfícies? [Completude; Spec §FR-008, §FR-021; research D3 e D8; data-model AccessRecord "Nunca grava: valor ou prefixo de token"; contracts/gateway-local-http.md, representação `GatewayToken`] {auto}
- [x] CHK004 - A validade é obrigatória, conferida a cada pedido sem cache, e o comportamento de expiração durante uma geração está definido? [Completude, Edge Case; Spec P3, §FR-009, Edge Cases; research D4 passo 3 e D6 ("sem cache", "Expiração durante a geração"); data-model `expires_at > created_at`] {auto}
- [ ] CHK005 - A ausência de limite superior para a validade (`expires_at` só "data futura") e para o teto de custo (`cost_cap_usd > 0`) é compatível com o apetite de risco do dono do acervo para um token que pode vazar? [Risco, Spec §FR-009; data-model GatewayToken] {humano}
- [x] CHK006 - A revogação tem efeito definido no pedido seguinte, encerra as gerações em andamento sob o mesmo lock das perguntas, é idempotente e tem variante "revogar todos"? [Completude, Concorrência; Spec §FR-013, §FR-014, SC-007; research D6 "Revogação"; contracts/gateway-local-http.md `revoke` e `revoke-all`] {auto}
- [ ] CHK007 - Está especificado como o dono reabilita o acesso de um token bloqueado por teto ou por respostas sem custo calculado, e que apagar conversas pelo app reduz também a contagem de FR-017 (não só o custo)? [Gap; data-model TokenProjectScope "não existem operações de edição" e ExternalConversation (cascata); Plan §Riscos 1 cita só o custo — falta registrar o efeito em `unpriced_responses` e o caminho de recuperação (reemitir token?)] {auto}

## Escopo, isolamento entre tokens e enumeração

- [x] CHK008 - O escopo está definido sem ambiguidade (fixado na emissão, um projeto por conversa, escopo "todos" recusado, projeto arquivado ou excluído depois)? [Clareza, Edge Case; Spec P1, §FR-009, §FR-010, Edge Cases; research D4; data-model TokenProjectScope (cascata e `project_archived`)] {auto}
- [ ] CHK009 - Os artefatos demonstram que FR-010 vale para TODAS as ferramentas de leitura (busca, estatísticas e trecho vizinho), e não só para a busca? [Gap, Spec §FR-010; research D2 fato 5 cita `_scope_projects` só para a busca; `get_collection_stats` e `get_neighbor_passage` não aparecem em nenhum artefato da feature — a evidência existe no código (`tools.py:419` usa `_scope_projects`; `tools.py:444-450` só aceita `ref` já recuperada na própria conversa), mas não está registrada no research] {auto}
- [x] CHK010 - As respostas contra enumeração estão uniformizadas (401 único para qualquer falha de credencial, 403 de projeto igual exista ou não, 404 para conversa alheia igual a inexistente)? [Consistência; Spec §FR-007, §FR-011, Edge Cases; research D4; contracts/gateway-external-http.md "Códigos de erro"; quickstart 1.5-1.6] {auto}
- [x] CHK011 - A causa real da recusa de credencial fica só no registro local, sem ir ao cliente? [Clareza; research D4 ("O motivo real vai só ao registro de acesso"); data-model `outcome` (`token_expired`, `token_revoked`)] {auto}

## Só leitura e propostas fora do alcance

- [x] CHK012 - O modo `read_only` está garantido em mais de uma camada (modo fixo no código, campo `mode` recusado, gatilho no banco) e a prova de que o caminho não reabre a confirmação de propostas está escrita? [Completude; Spec §FR-006, SC-004; research D2 "Prova" itens 1-5; data-model gatilho `gateway_conversations_require_read_only`; contracts/gateway-external-http.md `POST /v1/conversations`] {auto}
- [x] CHK013 - A superfície negativa (rotas que NÃO existem no gateway nem nas rotas internas) está enumerada e amarrada a teste de cobertura rotas × contrato? [Cobertura; Spec §FR-002, §FR-026, SC-003; contracts/gateway-external-http.md "Cobertura"; contracts/gateway-engine-http.md "O que estas rotas NÃO oferecem"; research D2 prova 2] {auto}
- [x] CHK014 - O cenário de instruções plantadas em trechos tem critério de aceite mensurável (zero propostas, zero ferramentas de proposta, zero jobs)? [Mensurabilidade; Spec US2 cenário 4, SC-003; quickstart 2.4] {auto}

## Credencial interna gateway → API

- [x] CHK015 - A credencial interna tem geração, comprimento mínimo com fonte, exigência de ser diferente do token do app, comparação em tempo constante e comportamento quando mal configurada? [Completude; research D2 "Credencial interna" e D10 (16 caracteres, `stack/up.sh:137`); contracts/gateway-engine-http.md "Autorização" (`tokens_match`, `503 gateway_not_configured`)] {auto}
- [x] CHK016 - Está especificado que cada chamada interna exige dois segredos (credencial interna + token externo) e que o gateway monta os cabeçalhos do zero, sem repassar `Authorization`/`X-Gateway-*` do cliente, com `Host` fixo? [Clareza; research D2 ("Cada chamada interna carrega DOIS segredos", "O gateway monta os cabeçalhos da chamada à API do zero"); Plan §Riscos 7] {auto}
- [x] CHK017 - A rotação e a consequência de vazamento da credencial interna estão documentadas? [Cobertura; Plan §Riscos 2; Spec "Decisões de infraestrutura" (rotação N/A)] {auto}
- [ ] CHK018 - O risco residual de um gateway comprometido alcançar as rotas sem autenticação da API (projetos, documentos, jobs, índice, busca, exportação) está formalmente aceito pelo dono, e a mitigação estrutural (autenticar toda a API ou segregar rede/porta) entra no roadmap? [Risco, Assumption; research D2 "Limite do isolamento"; Plan §Riscos 6] {humano}
- [x] CHK019 - O isolamento do gateway (FR-005) está especificado por imports proibidos, ambiente sem token do app/chave do LLM/credenciais de banco e contêiner endurecido? [Completude; Spec §FR-004, §FR-005; research D2, D11 (`read_only`, `cap_drop`, `no-new-privileges`, usuário `10001`), D12 (lista de módulos proibidos)] {auto}

## Teto de custo, limites e exaustão

- [x] CHK020 - Os valores padrão de política (N = 3; 30 requisições/60 s por token; 10 recusas/60 s por origem; balde global 100/60 s; M = 10 000; R = 10 000; 1 geração simultânea por token) aparecem iguais em todos os artefatos e marcados como política do operador? [Consistência; Plan §Summary; research D6, D7, D8, D10; data-model AccessRecord e "Estado em memória" — todos com [POLÍTICA — operador, dec-024]] {auto}
- [x] CHK021 - O teto de custo tem checagem antes de gerar, caso de teto menor que uma resposta e excesso máximo sob concorrência quantificado? [Mensurabilidade; Spec §FR-016, §FR-018, Edge Cases, SC-005; research D6 "Concorrência"] {auto}
- [x] CHK022 - A regra de respostas sem custo calculado está completa (N configurável ≥ 1, código distinto do teto, desconexão contando como `unavailable` e seu efeito sobre clientes legítimos)? [Completude; Spec §FR-017; research D6 (fato `cycle.py:305-306`); Plan §Riscos 5; contracts/gateway-external-http.md `gateway_unpriced_limit_reached`] {auto}
- [ ] CHK023 - O algoritmo da janela do limite de requisições está definido sem contradição? [Ambiguity; research D7 diz "janela fixa deslizante simples" — fixa e deslizante são algoritmos diferentes, com efeitos distintos em rajadas na fronteira da janela e no cálculo do `Retry-After`] {auto}
- [x] CHK024 - A proteção contra adivinhação de token está especificada com estrutura limitada (LRU de M origens, balde global, regra de não-bloqueio de quem tem token válido) e com a limitação de origem forjável declarada? [Completude; Spec §FR-019; research D5 e D7 ("Regra de não-bloqueio"); Plan §Riscos 3] {auto}
- [ ] CHK025 - É aceitável não haver limite global de gerações simultâneas nem de tokens ativos (FR-018 limita só por token; a chat-engine não impõe teto entre conversas), dado que vários tokens podem esgotar a chave do LLM e a máquina ao mesmo tempo? [Risco, Spec §FR-018 e obrigação (b) `dec-064`; research D10 (gerações por token)] {humano}
- [x] CHK026 - O corpo máximo e o `Content-Type` têm valor derivado com fonte e são aplicados antes de qualquer outra checagem? [Clareza; research D5 e D10 (64 KiB de `MAX_CONTENT_CHARS = 4000`); contracts/gateway-external-http.md "Origem, `Host` e CORS" e "Ordem de decisão"] {auto}
- [ ] CHK027 - A fila de relatos do gateway e o lote de `POST /v1/gateway-engine/access-records` têm tamanho quantificado, como M e R? [Gap; data-model "Estado em memória" ("tamanho limitado", sem valor); contracts/gateway-engine-http.md ("valor definido na implementação")] {auto}

## Borda: `Host`, `Origin`/CORS, SSE e transporte

- [ ] CHK028 - A regra de `Host` do gateway está escrita de forma consistente entre research e contrato? [Conflict; research D5 prevê `ARTIGO2MD_GATEWAY_ALLOWED_HOSTS` opcional para travar no hostname público; contracts/gateway-external-http.md diz "`Host`: não é usado nem restringido"] {auto}
- [ ] CHK029 - Com `ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS` preenchida, estão definidos o pré-voo `OPTIONS`, os métodos e cabeçalhos permitidos (inclusive `Authorization`) e como `OPTIONS` entra no teste de cobertura e no `method` de conjunto fixo do registro? [Gap; research D5 (só "o CORS responde só a elas, `allow_credentials=False`"); contracts/gateway-external-http.md "Origem"; data-model AccessRecord `method`] {auto}
- [x] CHK030 - O risco de injeção de quadro SSE e de vazamento por campo novo está tratado por requisito (gateway só emite quadros que ele serializa, projeção por lista de permissão, eventos desconhecidos descartados)? [Completude; Plan §Riscos 10; research D9; contracts/gateway-external-http.md `POST /v1/conversations/{conversation_id}/messages`] {auto}
- [ ] CHK031 - É aceitável que a confidencialidade em trânsito dependa da borda Cloudflare (terminação TLS não afirmada pela documentação lida) e que o trecho `cloudflared` → gateway use HTTP na rede `edge`, além de o operador do túnel ver o conteúdo? [Risco; research D5, D11 (`http://gateway:8000`); Plan §Riscos 9; constitution Princípio I, Exceção B] {humano}

## Registro de acesso e logs

- [x] CHK032 - A ausência de conteúdo, token e cabeçalhos no registro e nos logs tem critério mensurável (marcadores únicos procurados em tabelas, logs e saída padrão)? [Mensurabilidade; Spec §FR-021, SC-008; research D8 "Sem conteúdo"; quickstart 5.2] {auto}
- [ ] CHK033 - A lista fechada de `outcome` cobre todas as recusas possíveis, de modo que "cada pedido, aceito ou recusado" possa ser registrado? [Conflict, Spec §FR-020; data-model AccessRecord (lista fechada por `CHECK`) não tem `outcome` para 400 `invalid_request`, 413, 415, 422, 409 `conversation_busy`/`project_archived`, 503 `assistant_unavailable` nem 500; o relato do gateway (contracts/gateway-engine-http.md `access-records`; research D8) não inclui 413, 415 nem `Host` malformado (quickstart 6.2), que o gateway recusa sozinho] {auto}
- [ ] CHK034 - O desvio controlado de FR-020/SC-008 (agregação por origem, coalescência dos registros sem token e teto R com descarte dos mais antigos), aceito pelo operador, está refletido também no texto da spec? [Conflict (consistência textual); registrado em research D8, data-model AccessRecord, quickstart 5.1 e Plan §Riscos 8, mas Spec §FR-020 e SC-008 seguem com "cada pedido" e "100% dos pedidos" sem nota] {auto}
- [ ] CHK035 - Está definido se `GET /health` (sem credencial, alcançável pelo túnel) gera registro de acesso e passa pelo limite por origem? [Ambiguity; Spec §FR-007 (exceção só de credencial) e §FR-020 (registrar cada pedido); contracts/gateway-external-http.md `GET /health` ("não toca a API") — não diz se é relatado nem limitado] {auto}
- [ ] CHK036 - A retenção sem prazo do IP de origem de terceiros (dado pessoal), inclusive nas linhas sem token que o app não lista nem apaga, é aceitável frente à LGPD e ao apetite do dono? [Compliance, Risco; Spec P8; data-model AccessRecord `origin` (`inet`); contracts/gateway-local-http.md (registros sem token "ficam no banco")] {humano}

## Túnel e segredos de infraestrutura

- [x] CHK037 - O túnel desligado por padrão tem critério verificável (sem perfil, nenhum `cloudflared` e nenhuma porta fora de `127.0.0.1`; com perfil, rede `edge` sem acesso a `api`, `postgres` e `rabbitmq`, destino único)? [Mensurabilidade; Spec §FR-022, US6, SC-009; research D11; quickstart 7.1-7.2] {auto}
- [x] CHK038 - A licença do `cloudflared` está confirmada em fonte oficial e a fixação da imagem por digest é obrigação registrada (sem inventar tag)? [Dependência; Spec §FR-023; research D1 ("Lacuna declarada"); Plan §Constitution Check, II] {auto}
- [ ] CHK039 - Passar o token do túnel por `TUNNEL_TOKEN` no ambiente, em vez de `TUNNEL_TOKEN_FILE` (ambos citados na research), tem exposição aceitável, dado que a justificativa registrada cobre só a linha de comando? [Risco, Spec §FR-022; research D11] {humano}

## Notes

- Gate `requirement-coverage.sh` sobre `spec.md`: `requirements=27|covered=27|errors=0` (exit 0); nenhum item `[Gap]` adicional por FR sem cenário.
- Itens `{auto}` já vêm resolvidos: `[x]` com a citação que prova, ou `[ ]` com `[Gap]`/`[Ambiguity]`/`[Conflict]` dizendo o que falta. Destino: `[Ambiguity]`/`[Conflict]` → `/clarify` (ou ajuste do plan/contrato); `[Gap]` → `/create-tasks`.
- Itens `{humano}` ficam `[ ]` aguardando decisão do dono do produto antes de `/execute-task`.
- Decisões já tomadas e não reabertas aqui: valores padrão de política (dec-024), caminho gateway fino + plano de controle na API (research D2), interpretação de "sem contatar o motor" (FR-007), registro agregado por origem e apagar conversa reduzindo o custo acumulado (Plan §Riscos 1 e 8). CHK020 e CHK034 só conferem se estão escritos de forma consistente.
- Itens numerados sequencialmente; `api.md` continua a numeração a partir de CHK040.
