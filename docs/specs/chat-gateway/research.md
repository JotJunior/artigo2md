# Research: Gateway externo do chat (chat-gateway)

**Feature**: `chat-gateway` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

Convenções deste arquivo (Constitution V, veracidade):

- **[FONTE]** = dado lido de código, contrato, documentação oficial ou página oficial lida nesta etapa (a fonte vem
  citada). **[PROPOSTA — a validar na implementação]** = decisão de projeto desta feature, nunca afirmada como fato
  externo. **[POLÍTICA — operador, dec-024]** = valor sem fonte externa, decidido pelo operador como política (resposta
  ao bloqueio `block-002`); não é fato externo nem derivação.
- Nenhum nome de rota, campo, tabela, variável ou código de erro novo é fato externo: são propostas do `plan`.

Nenhuma pergunta `NEEDS CLARIFICATION` restou na spec (FR-017 e FR-024 foram respondidas na sessão de clarify de
2026-12-08). Os pontos que a spec manda o `plan` resolver estão em D2 (como o gateway alcança o motor), D5 (cabeçalho
`Host`) e D1 (licença).

---

## Decision 1: licença do `cloudflared` (FR-023, Princípio II, SC-010)

**Decision**: adotar o `cloudflared` como serviço de container opcional (perfil do compose). Licença confirmada:
**Apache-2.0**, compatível com o Princípio II (licença permissiva; roda sem modificação do código-fonte).

**Fonte oficial lida nesta etapa (2026-12-08)**:

- Arquivo `LICENSE` do repositório oficial, `https://github.com/cloudflare/cloudflared/blob/master/LICENSE`: texto "Apache
  License / Version 2.0, January 2004 / http://www.apache.org/licenses/", sem termos adicionais nem licença separada
  para partes do código; o único "Copyright" é o gabarito não preenchido do Apêndice (`Copyright [yyyy] [name of
  copyright owner]`). Seção 6 do texto: a licença "does not grant permission to use the trade names, trademarks,
  service marks, or product names of the Licensor" (só marca; não limita o uso do software).
- Página do repositório, `https://github.com/cloudflare/cloudflared` (barra lateral): "Apache-2.0 license".
- README do repositório: "A Docker image of `cloudflared` is available on DockerHub"
  (`https://hub.docker.com/r/cloudflare/cloudflared`) — imagem `cloudflare/cloudflared`, registro Docker Hub.

**Lacuna declarada (não preenchida)**: a documentação oficial do túnel usa `cloudflare/cloudflared:latest`
(`https://developers.cloudflare.com/tunnel/get-started/`), que não é um valor fixável. O plan NÃO inventa tag nem
digest: a task de implementação MUST consultar o Docker Hub, fixar a imagem por digest (precedente: `stack/compose.yaml`,
imagem do Postgres com `@sha256`) e registrar a tag e a data da consulta em `stack/THIRD_PARTY_LICENSES.md`.

**Rationale**: o Princípio II manda verificar a licença em fonte oficial no `plan`; a emenda 2.0.0 deixou isso como
pendência explícita (`docs/constitution.md`, "TODOs pendentes"). O `cloudflared` entra só como imagem de container
opcional, nunca como dependência de código do projeto.

**Alternatives considered**: instalar o binário no host (descartado: o app não o gerencia e o perfil do compose é o
pedido da spec); túnel de outro fornecedor (fora do pedido; a Exceção B da constitution cita Cloudflare Tunnel).

**Dependências novas de código**: nenhuma. O gateway usa `fastapi`, `uvicorn` e `httpx`, que já estão no grupo `api`
(`pyproject.toml`, `[dependency-groups] api`), e a biblioteca padrão (`hashlib`, `hmac`, `secrets`, `ipaddress`).

---

## Decision 2: como o gateway alcança o motor sem o token do app nem a chave do LLM (obrigações `dec-062` e `dec-064`)

**Fatos do código** [FONTE]:

1. Toda rota de `/v1/conversations` e de `/v1/assistant` exige o token do app: `dependencies=_read`/`_write` →
   `require_assistant_read`/`require_assistant_write` (`src/artigo2md/api/routes/conversations.py:47-48`;
   `src/artigo2md/api/routes/assistant.py`), que chamam `tokens_match(assistant.app_token, _bearer_token(request))` e levantam
   `app_token_invalid` (401) se diferir (`src/artigo2md/api/security.py:244-255`). **Só essas duas famílias de rota têm
   autenticação por token**: `projects`, `documents`, `jobs`, `events`, `results`, `status`, `index` e `search`
   (`src/artigo2md/api/routes/__init__.py:19-31`) NÃO dependem de credencial alguma e confiam no loopback (a única guarda
   delas é o `HostGuard`, que olha o cabeçalho `Host`, controlado pelo cliente). Achado da verificação de veracidade de
   2026-12-08, que corrigiu a versão anterior deste texto ("TODA rota existente recusa"), que era falsa. Um segredo diferente
   do token do app é recusado pelas rotas de conversa e do assistente, que são as que importam para `dec-062`.
2. A chave do LLM vive só na memória da API (`CLAUDE.md`, seção `llm/`); `artigo2md.llm` só é importado dentro dos
   handlers que geram texto (`conversations.py`, docstring do módulo; `_chat_provider`, linhas 248-273). O motor
   (`ChatEngine`) e a geração rodam no processo da API (`src/artigo2md/api/chat/engine.py`, docstring: "Premissa
   herdada da API: um único processo").
3. `POST /v1/conversations` aceita `mode` e o grava imutável; `chat_conversations.mode` só aceita `full` ou `read_only`
   (`src/artigo2md/store/migrations/0006_chat.sql`, `chat_conversations_mode_check`); nenhuma operação do store o altera
   (`repository.py:2327-2348`, docstring).
4. Em conversa `read_only`, `propose_action` NÃO é oferecida ao modelo (`tool_names_for_mode`,
   `src/artigo2md/api/chat/tools.py:150-154`) e, se o modelo a chamar mesmo assim, `run_propose_action` devolve
   `not_allowed` sem gravar nada (`tools.py:505-512`). A criação de job só ocorre em `confirm_and_publish`, chamada só
   pela rota `.../proposals/{id}/confirm` (`conversations.py:327-339`).
5. O escopo de busca de uma conversa com `project_id` fixo é só esse projeto (`_scope_projects`, `tools.py:278-297`).
   **Prova por ferramenta (tarefa 1.5, CHK009; código lido em 2026-12-08)**: `_scope_projects(services, conversation, project_id)`
   (`src/artigo2md/api/chat/tools.py:278-297`): com `conversation.project_id` não nulo (sempre o caso no canal externo, P1 e gatilho de
   `gateway_conversations`), um `project_id` do modelo diferente do da conversa devolve `out_of_scope` (`tools.py:287-289`) e a
   lista de projetos é só `[get_project(conversation.project_id)]`. As três ferramentas de leitura:
   - `search_passages`: `run_search_passages` chama `_scope_projects` (`tools.py:353`) e só busca em `projects` devolvidos
     (`tools.py:363-365`).
   - `get_collection_stats`: `run_get_collection_stats` chama `_scope_projects` (`tools.py:419`) e só lê índice e documentos dos
     `projects` devolvidos; as contagens são só desse projeto.
   - `get_neighbor_passage`: não recebe `project_id`; `store.get_passage_by_ref(conversation.id, args.ref)` (`tools.py:453`) filtra
     por `p.conversation_id = $1 AND p.ref = $2` (`repository.py`, `_PASSAGE_BY_REF_SQL`), de modo que só alcança trecho já
     recuperado NESTA conversa; o vizinho vem da MESMA `run_id` (`tools.py:458`, `get_neighbor_chunk`), isto é, do mesmo documento,
     portanto do mesmo projeto. `ref` de outro projeto ou inventada ⇒ `invalid_arguments`.
   Conclusão: nenhuma das três alcança projeto fora do escopo da conversa; nenhuma ferramenta acusou bloqueio humano. A prova é
   estática; o teste dinâmico entra em quickstart 1.11 e 2.x.
6. Custo por mensagem fica em `chat_messages.cost_status` e `cost_amount_usd`; o total da conversa é calculado na leitura
   (`chat/cost.py`; `conversation_cost_totals`, `repository.py:2861`), sem coluna de total.

**Decision** [PROPOSTA — a validar na implementação]: gateway **fino** (serviço de borda) + **plano de controle do
gateway dentro da API**, ligados por uma **credencial interna** distinta do token do app.

- **Gateway** (processo novo, `artigo2md.gateway`, imagem da API reaproveitada, serviço `gateway` no compose): só fala
  HTTP; não abre banco, não fala com o RabbitMQ, não importa `artigo2md.llm`, `artigo2md.store`, `asyncpg`,
  embeddings nem conversão (FR-005; teste de isolamento). Recebe só dois segredos de ambiente: a credencial interna e
  a URL da API na rede do compose. NÃO recebe o token do app, a chave do LLM, nem as credenciais do banco (FR-004).
- **Plano de controle na API** (módulo novo `artigo2md.api.gateway` + rotas novas sob `/v1/gateway-engine`, aceitas só com
  a credencial interna, e `/v1/gateway`, aceitas só com o token do app): valida o token externo, escopo, validade,
  revogação, teto, limites, grava o registro de acesso e chama o `ChatEngine` existente SÓ para conversas `read_only`
  ligadas ao token.
- **Credencial interna**: nova variável de ambiente [PROPOSTA — nome a validar] `ARTIGO2MD_GATEWAY_ENGINE_KEY`, gerada
  pelo `stack/up.sh` na primeira subida com o mesmo método do token do app (32 bytes de `/dev/urandom` em hexadecimal,
  `stack/up.sh:195`) e entregue às duas pontas pelo compose. A API MUST recusar iniciar o plano de controle (responder
  `503 gateway_not_configured` nas rotas dele) se a credencial estiver ausente, curta demais (mesmo mínimo de 16
  caracteres que o `up.sh` já impõe ao token do app, `stack/up.sh:137`) ou **igual ao token do app**.
- **`Host` da chamada à API**: a API instala o `HostGuard` em toda a aplicação (`security.py:42,70-86`) e recusaria `Host: api:8000`
  (400). O gateway MUST enviar `Host: 127.0.0.1` (valor fixo aceito pelo guarda, nunca derivado do cliente) em toda chamada à API.
  A API não muda; o teste de integração cobre a chamada real.
- **O gateway monta os cabeçalhos da chamada à API do zero** (lista de permissão: `Authorization` interno, `X-Gateway-Token`
  extraído do `Authorization` do cliente, `X-Gateway-Origin` calculado por ele, `Content-Type`): nenhum cabeçalho `X-Gateway-*` ou
  `Authorization` enviado pelo cliente é repassado como veio, para o cliente não forjar origem nem credencial interna.
- **Cada chamada interna carrega DOIS segredos**: a credencial interna (`Authorization: Bearer ...`) e o token externo
  do cliente, repassado tal como veio num cabeçalho próprio (`X-Gateway-Token`). A API valida o token externo a cada
  chamada. Consequência: quem só tem a credencial interna não faz nada (falta token externo válido), e quem só tem o
  hash de um token no banco não faz nada (a API compara o hash do valor apresentado; o hash não é credencial).

**Prova de que o caminho não reabre a confirmação de propostas** (a conferir por testes; cada item cita a evidência):

1. Credencial interna ≠ token do app (validado na partida) ⇒ as rotas que exigem o token do app (`/v1/conversations/**`, inclusive
   `confirm` e `decline`, e `/v1/assistant/**`) a recusam com 401 `app_token_invalid` (fato 1). Teste: enumerar `app.routes`,
   identificar as que dependem de `require_assistant_read`/`require_assistant_write` e exigir 401 com a credencial interna, nunca 2xx.
   As rotas sem autenticação (projetos, documentos, jobs, índice, busca etc.) não são protegidas por esta credencial; ver "Limite do
   isolamento" abaixo.
2. As rotas internas NÃO incluem `confirm`, `decline`, `cancel`, `DELETE`, listagem de conversas do app, busca,
   documentos, jobs, projetos, índice, assistente nem exportação. O conjunto é exatamente o do contrato
   `contracts/gateway-engine-http.md` (teste de cobertura rotas × contrato).
3. Toda conversa alcançável pelas rotas internas é resolvida por JOIN em `gateway_conversations` e só nasce com
   `mode = read_only`: o código da rota passa o modo fixo; o banco confere por gatilho (precedente:
   `chat_proposals_require_job` em `0006_chat.sql`). Cliente não envia `mode` (`extra="forbid"`).
4. `read_only` ⇒ `propose_action` não é oferecida e é recusada se chamada (fatos 4); nenhuma proposta é gravada, logo
   nenhum `ActionProposal` existe para ser confirmado, nem pelo app, com o token do app, em conversa criada pelo gateway
   (a rota de confirmação do app opera sobre proposta existente; sem proposta, 404).
5. O gateway descarta qualquer evento `proposal_created` e qualquer campo `proposals` na projeção (D9) — defesa extra.

**Rationale**: a spec proíbe o gateway de guardar o token do app e a chave do LLM (FR-004, FR-005) e o motor só existe
na API (fato 2); logo o gateway precisa chamar a API. A credencial interna distinta é o exemplo que a própria spec dá
("Pontos que o `plan` MUST resolver"). Manter token, escopo, teto e registro DENTRO da API evita dar credencial de banco
ao serviço exposto ao túnel: um gateway comprometido herda só a credencial interna, que sozinha não abre as rotas internas
(cada chamada exige token externo válido) e que, nessas rotas, só alcança conversas `read_only`.

**Limite do isolamento (residual, para revisão do operador; achado de segurança medium)**: o gateway é o componente exposto ao
túnel e está na mesma rede do compose que a API. As rotas da API sem autenticação (fato 1) continuam alcançáveis por quem
controlar o código do gateway (execução de código nele, que nenhuma rota do gateway oferece por desenho: ele só repassa JSON
validado a uma URL fixa e nunca usa URL vinda do cliente). Nesse cenário, as rotas de jobs, documentos, índice e exportação da
API ficam ao alcance. A credencial interna NÃO é o que protege essas rotas. Mitigações desta feature: superfície mínima do
gateway, contêiner endurecido (sem escrita no disco, `cap_drop`, `no-new-privileges`, usuário sem privilégio), testes de
isolamento de import e de rotas, nenhuma URL do cliente. Mitigação estrutural FORA desta feature: autenticar toda a API ou
segregar a rede/porta das rotas internas do gateway — recomendada como feature futura, decisão do operador. **Decisão do operador (tarefa 1.9.4, CHK018, dec-045)**: risco residual ACEITO; a mitigação estrutural foi registrada no roadmap (`docs/roadmap.md`, "Pendências estruturais") e não é implementada nesta feature.

**Alternatives considered**:

- **Gateway com acesso direto ao Postgres** (papel restrito ou o usuário da stack): descartado. O serviço exposto ao
  túnel ganharia credencial de banco (com o usuário da stack, leitura de todo o Markdown do acervo), e criar papel
  restrito exige provisionar senha fora do SQL imutável das migrações (`0006_chat.sql` declara arquivos imutáveis,
  conferidos por checksum). Complexidade e superfície maiores sem ganho: a geração precisaria chamar a API de qualquer jeito.
- **Gateway com o token do app**: proibido pela spec (FR-004) e pela obrigação `dec-062`.
- **API aceitando o token externo direto, sem serviço novo**: descumpre FR-001 (serviço separado) e exporia a `project-api`
  ao túnel (Exceção B).
- **Gateway repassando só o hash do token**: descartado; o hash passaria a ser credencial (vazamento do banco +
  credencial interna = personificação). Repassar o valor mantém o hash inútil como credencial.

**Interpretação a registrar (revisão do operador)**: FR-007 pede recusar "sem contatar o motor". Este plan interpreta
"motor" como o `ChatEngine` e o provedor de LLM (geração), não a verificação do token. O gateway recusa localmente,
sem chamar a API, o que é decidível localmente (token ausente, repetido, fora do formato, rota inexistente, método
inválido, limite por origem estourado); token bem formado e desconhecido, expirado, revogado ou fora do limite é
decidido pelo plano de controle da API, que responde com o MESMO corpo de erro e nunca chega ao `ChatEngine` nem ao
provedor.

**Classificação estrutural (gate de eixos)**: nenhum eixo estrutural é decidido por este plan. Linguagem/runtime
(Python/FastAPI), persistência (Postgres da stack), ambiente (macOS, containers locais) e a arquitetura de alto nível
("serviço separado da `project-api`, só em loopback") já estão fixados em `docs/briefing.md` (linha 114: "Gateway do
chat em loopback, exposto por Cloudflare Tunnel, com token emitido pelo app"), `docs/roadmap.md` (item 15), na
constitution 2.0.0 (Exceção B) e na spec (FR-001). O que D2 decide é o caminho DENTRO dessa arquitetura, que a spec
delegou ao `plan` com esse exemplo. O operador pode revisar D2 antes do `create-tasks`.

---

## Decision 3: formato, geração e armazenamento do token externo (FR-007, FR-008, FR-009)

**Decision** [PROPOSTA]:

- Valor: 32 bytes aleatórios (`secrets.token_bytes(32)`), codificados em base64url sem preenchimento, com prefixo fixo
  `a2m_gw_` para reconhecer o formato sem consultar nada. 32 bytes = precedente do projeto (token do app,
  `stack/up.sh:195`, `od -N32`). Formato válido (local no gateway e na API): `^a2m_gw_[A-Za-z0-9_-]{43}$`
  (32 bytes em base64url sem preenchimento = 43 caracteres: cálculo `ceil(32*8/6)`).
- Guarda: só `SHA-256` do valor (`hashlib.sha256`, 32 bytes) em `gateway_tokens.token_hash`, único. Com 256 bits de
  entropia, hash rápido basta (não há palavra-passe de baixa entropia a proteger); a busca é por igualdade do hash.
  Ataque de tempo na busca por índice não ajuda o atacante: ele não controla prefixos do hash sem inverter o SHA-256.
- Credencial interna: comparada com `tokens_match` (`hmac.compare_digest`, `security.py:237-241`).
- O valor aparece uma única vez, na resposta da emissão (P5); nunca em log, registro de acesso, erro ou listagem (FR-008).
  Cabeçalhos `Authorization` e `X-Gateway-Token` nunca são registrados (o logger do projeto já não registra valores de
  cabeçalho, ver `security.py`, comentários "o valor não é registrado").

**Rationale**: reaproveita padrão e primitivas do projeto, sem dependência nova. **Alternatives considered**: JWT
(descartado: revogação imediata e hash-only pedem estado no servidor de qualquer forma; adiciona dependência);
bcrypt/argon2 (descartado: dependência nova e desnecessária para segredo de alta entropia).

---

## Decision 4: autorização por pedido, escopo e isolamento entre tokens (FR-009 a FR-011)

**Decision** [PROPOSTA]: a cada chamada interna, o plano de controle (1) valida o formato do token, (2) busca por hash,
(3) confere `revoked_at IS NULL` e `expires_at > now()`, (4) aplica limites (D7), (5) resolve a conversa por
`gateway_conversations` filtrando `token_id` (conversa de outro token ou do app ⇒ `404 not_found`, igual a inexistente,
FR-011). Criar conversa exige `project_id` inteiro positivo presente em `gateway_token_projects` do token e projeto
ativo (o `store.create_conversation` já recusa inexistente `404` e arquivado `409`, `repository.py:2327-2348`); `project_id`
nulo/ausente é recusado (P1: sem escopo "todos"). Projeto fora do escopo ⇒ `403 gateway_project_not_allowed`, o MESMO
código exista o projeto ou não (evita enumerar projetos). Evidência de que o escopo da CONVERSA vale também para todas as ferramentas de leitura: D2, fato 5 (tarefa 1.5).

Token inválido por qualquer causa (ausente, malformado, desconhecido, expirado, revogado) ⇒ `401 gateway_token_invalid`,
mesmo corpo e mesma mensagem, sem indicar a causa (Edge Cases). O motivo real vai só ao registro de acesso
(`outcome`), que é local e nunca devolvido.

---

## Decision 5: cabeçalho `Host`, `Origin` e CORS atrás do túnel (FR-025; ponto "Host atrás do túnel")

**Fatos** [FONTE: documentação oficial lida em 2026-12-08]:

- Cloudflare repassa o IP do cliente em `CF-Connecting-IP` ("`CF-Connecting-IP` provides the client IP address
  connecting to Cloudflare to the origin web server", `https://developers.cloudflare.com/fundamentals/reference/http-headers/`);
  a mesma página diz que esses cabeçalhos só devem ser confiados depois de autenticar a conexão Cloudflare→origem.
- O parâmetro `httpHostHeader` ("Sets the HTTP `Host` header on requests sent to the local service", default `""`,
  `https://developers.cloudflare.com/tunnel/reference/origin-parameters/`) existe, mas **a documentação lida NÃO diz
  qual `Host` a origem recebe por padrão**. Não encontrado: não será afirmado.
- Com túnel gerenciado remotamente (token), o roteamento (hostname público → serviço) é configurado no lado da Cloudflare;
  o perfil do compose não controla o `Host` entregue.

**Decision** [PROPOSTA]: o gateway NÃO depende do valor de `Host`. Não usa `HostGuard` da API (que só aceita
`127.0.0.1`/`localhost`, `security.py:42,70-86`, e recusaria o tráfego do túnel): a defesa que `HostGuard` dá (DNS rebinding
contra serviço loopback sem credencial) não se aplica porque TODA rota do gateway (exceto `/health`) exige token no
cabeçalho `Authorization`, que um navegador de terceiros não anexa sozinho. Regras (fechadas na tarefa 1.3, dec-039, CHK028): o `Host` é lido apenas para validar sintaxe (exatamente um cabeçalho, de 1 a 255
bytes, sem caracteres de controle) e nunca é usado para montar URL, redirecionamento nem registro; `Host` ausente, duplicado ou
malformado ⇒ `400 invalid_request`; qualquer `Host` bem formado é aceito. **A variável `ARTIGO2MD_GATEWAY_ALLOWED_HOSTS` NÃO existe**
(proposta anterior retirada): travar o `Host` não acrescenta defesa (o token vai em `Authorization`, que navegador de terceiros não
anexa sozinho) e, como a documentação lida não diz qual `Host` o túnel entrega, uma lista errada derrubaria o túnel. O teste do
plan cobre `Host` = `127.0.0.1`, `localhost`, `gateway:8000` (nome do serviço), um hostname público fictício e `Host`
malformado/duplicado/ausente.

`Origin`/CORS: nenhuma origem de navegador é liberada por padrão (Edge Cases). Pedido com `Origin` ⇒ `403 origin_not_allowed`
(mesmo código da API), mesmo o gateway sendo usado por "navegador ou script" (US1): o cliente navegador de terceiros
exigiria CORS e decisão de produto sobre origens, que fica para a `desktop-sharing`. Sem `Origin` (script, `curl`,
cliente nativo) passa. Nenhuma configuração de CORS é montada. Variável opcional [PROPOSTA]
`ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS` (vazia por padrão) permite ao operador liberar origens exatas; quando preenchida,
o CORS responde só a elas, sem credenciais de cookie (`allow_credentials=False`, igual ao `install_security`).
Comportamento com `ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS` preenchida (tarefa 1.3, dec-039, CHK029; [PROPOSTA]): pré-voo é `OPTIONS` com
`Origin` e `Access-Control-Request-Method`; origem listada ⇒ `204` sem corpo com `Access-Control-Allow-Origin` = a origem exata
(nunca `*`), `Vary: Origin`, `Access-Control-Allow-Methods: GET, POST`, `Access-Control-Allow-Headers: Authorization, Content-Type`,
`Access-Control-Expose-Headers: Retry-After` e **sem** `Access-Control-Allow-Credentials` (`allow_credentials=False`) e sem
`Access-Control-Max-Age` (nenhum número sem fonte; vale o padrão do navegador). Origem não listada ⇒ `403 origin_not_allowed`, com
ou sem pré-voo. O pré-voo não leva credencial: não passa por E4 a E6 e não consome o limite do token. Pedido real de origem listada
recebe `Access-Control-Allow-Origin` e `Vary: Origin` na resposta. `OPTIONS` não é rota do contrato (a camada de CORS responde):
fica FORA do teste de cobertura rotas × contrato, e `OPTIONS` sem `Origin` ou fora da lista é `404 not_found` (E2). `OPTIONS` entra
no conjunto fixo de `method` do registro: pré-voo recusado é registrado (`origin_not_allowed`); pré-voo aceito não é registrado
(sem token, sem conteúdo, só ocorre quando o operador lista origens). Nota para clientes de navegador: `EventSource` não envia
`Authorization`; o SSE deve ser lido com `fetch` e leitura de corpo em fluxo.


**Confidencialidade em trânsito (tarefa 1.9.5, CHK031, dec-047)**: o operador ACEITOU que a confidencialidade dependa da borda Cloudflare (a documentação lida não afirma a terminação TLS) e que o trecho `cloudflared` → gateway use HTTP na rede `edge`; o operador do túnel enxerga o conteúdo. Mitigação: aviso explícito na tela de compartilhamento do desktop (roadmap, item 16), que a `desktop-sharing` MUST mostrar antes de ligar o túnel.

IP de origem do pedido (FR-020 "origem quando o ambiente a informar"): `CF-Connecting-IP` se presente e válido
(`ipaddress.ip_address`), senão o endereço do par. Só IP válido é guardado (coluna `inet`); qualquer outro texto é
descartado, nunca registrado. Limite: quem alcança o gateway pela rede do compose pode forjar o cabeçalho; o
registro de origem é informativo e o limite por origem (D7) tem um balde global de reserva que não depende dele.

**Guardas herdadas** (FR-025): corpo só `application/json` e tamanho máximo, reaproveitando `BodyGuard`
(`security.py:135-204`) com `max_body_bytes` próprio de 64 KiB, derivado de `MAX_CONTENT_CHARS = 4000`
(`conversations.py:38`): no pior caso, 4000 pontos de código escapados em JSON como `\uXXXX\uXXXX` ocupam 12 bytes cada,
48 000 bytes, mais o objeto envolvente; 65 536 cobre com folga. `/docs`, `/redoc`, `/openapi.json` desligados
(`docs_url=None, redoc_url=None, openapi_url=None`, como `app.py:81`). Erros: `{"error": {"code", "message"}}` em português
(`errors.py`).

---

## Decision 6: custo por token, teto e respostas sem custo calculado (FR-015 a FR-017, FR-018)

**Fatos** [FONTE]: estados de custo `computed`, `unknown`, `unavailable`, `local_zero` (`cost.py`, `COST_STATUSES`);
`unknown` quando o modelo/tabela de preços não cobre e `unavailable` quando o uso é parcial ou ausente
(`src/artigo2md/llm/pricing.py`, docstring de módulo e linhas 171-205); só `computed` soma (`cost.py`, `conversation_totals`).
Fato adicional [FONTE: verificação de 2026-12-08]: uma geração cancelada (desconexão do cliente via `AnswerStream.close`, ou
`ChatEngine.cancel`, que é o que a revogação usa) é gravada SEMPRE como `cost_status = 'unavailable'`, forçado em `_finish`
(`src/artigo2md/api/chat/cycle.py:203,218,305-306`: "cancelada: o custo da chamada interrompida não é conhecido (Decision 12)"), e o
custo das chamadas já concluídas na mesma resposta é descartado. Consequência de desenho: **toda desconexão do cliente conta como
resposta sem custo calculado** (e o gasto real dela não entra no acumulado) — é o vetor que FR-017 manda conter, e também significa
que um cliente legítimo que desconecta N vezes é bloqueado; o padrão N = 3 foi decidido pelo operador ciente disso (`block-002`, dec-024).

**Decision** [PROPOSTA]:

- **Custo acumulado do token e contagem sem custo calculado NÃO são colunas**: são calculados na leitura, somando
  `chat_messages` das conversas do token (`gateway_conversations`), como o projeto já faz para a conversa
  (`research.md` da chat-engine, Decision 12). Sem contador para dessincronizar nem corrida de atualização.
  `computed_usd` = soma de `cost_amount_usd` onde `cost_status = 'computed'`; `unpriced_responses` = contagem de respostas
  `role = 'assistant'` com `cost_status IN ('unknown','unavailable')`; `local_zero` não soma nem conta como sem custo.
- **Teto (FR-016)**: antes de aceitar a pergunta, se `computed_usd >= cost_cap_usd` ⇒ `403 gateway_cost_cap_reached`.
- **Respostas sem custo calculado (FR-017, opção C do operador)**: se `unpriced_responses >= N` ⇒
  `403 gateway_unpriced_limit_reached` (código distinto do de teto). `N` é configurável por variável de ambiente
  [PROPOSTA — nome a validar] `ARTIGO2MD_GATEWAY_UNPRICED_LIMIT`, e o valor padrão é **3** **[POLÍTICA — operador, dec-024]**: não existe
  fonte externa para um número (ver D10). Inteiro ≥ 1 (N = 0 bloquearia tudo antes da primeira resposta).
- **Concorrência (FR-018, SC-005)**: a decisão (limite de requisições, teto, `unpriced`, gerações simultâneas) e a chamada
  `ChatEngine.ask` acontecem sob um `asyncio.Lock` POR TOKEN dentro do plano de controle. `ChatEngine.ask` insere a
  mensagem `generating` antes de devolver (`engine.py`, `ask`), então o próximo pedido do mesmo token, ao obter o lock, já
  conta a geração em andamento. Gerações simultâneas do token = mensagens `status = 'generating'` das conversas dele
  (consulta ao banco; segunda barreira além da memória do `ChatEngine`). Excesso de custo possível = apenas o custo das
  gerações já em andamento no instante da checagem (só respostas concluídas somam), no máximo o limite de simultâneas
  vezes o custo de uma resposta. Premissa herdada do `ChatEngine`: API de um único processo; com mais de um processo a
  segunda barreira do banco continua valendo para o limite de gerações, mas o lock por token não — registrado como limite
  conhecido.
- **Revogação (FR-013)**: adquire o MESMO lock por token das perguntas (sem isso, uma pergunta já aprovada poderia registrar a
  geração depois do passo de cancelamento e sobreviver à revogação; achado de revisão de segurança, abaixo), grava `revoked_at`
  (idempotente: não sobrescreve) e cancela cada geração ativa das conversas do
  token via `ChatEngine.cancel(conversation_id)` (API pública do motor; a mensagem fica `interrupted`). `revoke-all` faz o mesmo para
  todos os tokens ativos. O pedido seguinte já falha porque a API confere `revoked_at` a cada chamada (sem cache).
- **Expiração durante a geração**: a geração termina; novas perguntas falham em `expires_at` (Edge Cases).

**Alternatives considered**: contador `unpriced_count` e `spent_usd` em colunas atualizadas por gatilho (descartado:
duplica fonte de verdade e abre corrida); advisory lock do Postgres (descartado: a premissa de processo único do motor já
justifica o lock em memória, e o lock do banco não evitaria a corrida com a geração que ainda não inseriu a linha).

---

## Decision 7: limites de requisições e proteção contra adivinhação (FR-019)

**Decision** [PROPOSTA]:

- **Por token** (plano de controle da API, memória do processo, balde por `token_id`; janela deslizante por registro de instantes (algoritmo fechado na tarefa 1.3, dec-039, CHK023; ver abaixo)): cada
  chamada interna autenticada consome 1; excedeu ⇒ `429 gateway_rate_limited` com cabeçalho `Retry-After` (RFC 9110,
  segundos inteiros) e a mesma indicação na mensagem em português. Estado em memória: reinicia com a API (limite conhecido,
  sem agendador, coerente com a decisão de infraestrutura da spec). Tamanho limitado pelo número de tokens do banco.
- **Por origem para credencial inválida** (borda, memória do gateway): o gateway conta recusas `gateway_token_invalid`
  devolvidas pela API (e as que ele mesmo recusa por formato) por IP de origem; origem acima do limite recebe `429`
  SEM chamar a API. Estrutura limitada: no máximo `M` origens rastreadas (LRU) + um **balde global** de recusas que
  não depende do IP (cobre origem forjada e rotação de IP). Estourar `M` descarta as origens mais antigas, nunca cresce.
  **Regra de não-bloqueio (achado de revisão de segurança)**: o balde global só freia origens que JÁ têm ao menos uma recusa
  recente; uma origem sem recusa recente, e qualquer pedido com token já validado na janela, NUNCA é barrado pelo balde
  global. Sem essa regra, um ator sem credencial esgotaria o balde e negaria o serviço a quem tem token válido. Um pedido
  de origem nova com credencial inválida custa uma consulta por hash à API; esse custo é limitado pela capacidade da API e
  fica registrado como limite conhecido.
- **Algoritmo único da janela** (tarefa 1.3, dec-039, CHK023; vale para o balde por token, o por origem e o global): **janela
  deslizante por registro de instantes (sliding log)**. O balde guarda os instantes dos pedidos contados dentro dos últimos `W`
  segundos (no máximo `L` instantes); a cada pedido, descartam-se os instantes com idade >= `W`; se restam `L`, o pedido é
  recusado, senão o instante é guardado. Garantia: em QUALQUER intervalo de `W` segundos passam no máximo `L` pedidos (sem a rajada
  de até 2L na fronteira que a janela fixa permite). Memória: `L` instantes por balde, limitada porque `L` é configurado e o número
  de baldes é limitado (tokens do banco; `M` origens). `Retry-After` = `ceil(instante_mais_antigo + W - agora)` em segundos
  inteiros, no mínimo `1`. Recusas não entram no balde do token (só pedidos aceitos pela etapa); no balde por origem entram as
  recusas de credencial.
- **Valores padrão** **[POLÍTICA — operador, dec-024]**: janela de 60 s; 30 requisições por token por janela; 10 recusas por
  origem por janela; `M` = 10 000 origens rastreadas; balde global = 10 vezes o limite por origem na mesma janela (100 recusas
  por 60 s). Não há fonte externa; o operador os fixou como política (ver D10). Todos configuráveis por variável de ambiente
  [PROPOSTA — nomes a validar na task] com prefixo `ARTIGO2MD_GATEWAY_`.
- A busca por token válido por força bruta é inviável pelo tamanho do segredo (D3: 256 bits); o limite por origem é
  defesa em profundidade e proteção de capacidade, não a barreira principal.

---

## Decision 8: registro de acesso sem conteúdo (FR-020, FR-021, US5)

**Decision** [PROPOSTA]:

- Tabela `gateway_access_records` (ver `data-model.md`). Um registro por pedido que o gateway recebe. Quem grava:
  a API grava os pedidos que chegam às rotas internas (conhece `token_id` e o resultado); o gateway reporta à API os que
  ele mesmo encerrou (token fora do formato/ausente, rota inexistente, método inválido, `Origin` recusado, origem
  bloqueada, API indisponível), por `POST /v1/gateway-engine/access-records`, em lote e com fila LIMITADA em memória
  (descarta o mais antigo e incrementa um contador de descarte, nunca cresce sem controle — US5 cenário 5).
- **Registros sem token reconhecido (achado de revisão de segurança)**: pedidos com token ausente/inválido/desconhecido e rotas
  inexistentes NÃO geram uma linha por pedido sem limite: são coalescidos por (`outcome`, origem, janela do limite por origem, D7)
  num registro com `occurrences`, e o total de linhas com `token_id` nulo é limitado a `R` (as mais antigas saem quando o teto é
  atingido, na mesma transação da gravação). Sem isso, um ator sem credencial que alterne origens forjadas encheria o disco do
  Postgres compartilhado, e essas linhas nem seriam alcançadas pelo apagamento por token. `R` = 10 000 **[POLÍTICA — operador, dec-024]**.
- **Agregação das recusas por limite de origem**: pedidos recusados pelo limite por origem (D7) são gravados como UM
  registro por (origem, janela) com `occurrences = n`, para uma rajada não virar milhões de linhas. Isto é um desvio
  controlado de "um registro por pedido" (FR-020/SC-008): cada pedido continua contado e aparece no registro; o operador
  pode vetar na revisão do plan.
- Campos: instante, método, rota (modelo `/v1/conversations/{id}/messages`, nunca o caminho cru com valores), status
  HTTP, `outcome` (código curto: `accepted`, `token_invalid`, `token_expired`, `token_revoked`, `project_not_allowed`,
  `rate_limited`, `cost_cap_reached`, ...), `token_id` (quando reconhecido), origem (`inet` ou nulo), `occurrences`.
  O valor apresentado de token desconhecido NUNCA é gravado, nem parcialmente.
- **Sem conteúdo**: nenhum registro nem log do gateway ou do plano de controle contém pergunta, resposta, trecho,
  valor de token ou cabeçalho (FR-021, regra da chat-engine FR-028). Teste: semear marcadores únicos em pergunta, resposta,
  trecho e token e procurar em `caplog`, nas tabelas e na saída padrão (SC-008).
- Retenção (P8): fica até o app apagar (`DELETE /v1/gateway/tokens/{token_id}/access-records`).
- `last_used_at` do token: atualizado em pedido aceito.

---

## Decision 9: o que o gateway devolve ao cliente externo (FR-003, FR-006, US1 cenário 4)

**Decision** [PROPOSTA]: o gateway entrega uma **projeção por lista de permissão** (campos não listados são descartados,
nunca repassados por padrão), definida em `contracts/gateway-external-http.md`. Descartados, por não serem necessários ao
cliente externo e por expor configuração ou gasto do dono: `provider`, `model`, `usage`, `cost`, `proposals`,
`Conversation.cost`, e `tool_round.calls` (nomes de ferramenta). Mantidos: texto, estado, citações com documento, página e
trecho, avisos do servidor e contagens de conferência. Nenhum campo de caminho de arquivo do host, URL de download nem
Markdown completo existe nas representações do motor (`chat-http.md`, `Message`/`Annotations`), e a lista de permissão
impede que um campo futuro vaze.

SSE: o gateway lê o fluxo da API (`event:`/`data:`; `format_event`, `src/artigo2md/api/live.py:79-81`; comentário de
keep-alive `: keep-alive`, `live.py:33-34`, a cada 15 s), reescreve cada quadro pela projeção e repassa. Evento
desconhecido ou `proposal_created` é descartado (e contado, sem conteúdo). Fim do fluxo = `message_final`, ou um único quadro `error` (`gateway_unavailable`, mensagem fixa) se o fluxo com a API se romper antes dele; os cabeçalhos do SSE (`Content-Type: text/event-stream`, `Cache-Control: no-cache`, `X-Accel-Buffering: no`) são fixados pelo gateway, nunca copiados da API (tarefa 1.4, dec-040). Desconexão do
cliente externo fecha a conexão com a API, o que cancela a geração (comportamento da chat-engine, `AnswerStream.close`;
P6: sem rota de cancelamento externa).

Conteúdo do modelo e `passage.text` continuam não confiáveis: o gateway não os interpreta nem executa; o contrato repete
a obrigação do cliente (`chat-http.md`, "Obrigações do consumidor").

---

## Decision 10: valores padrão numéricos e suas fontes (spec: "valores padrão saem do plan, com fonte")

Esta decisão separa o que tem fonte do que NÃO tem. O `plan` não inventa número: valor sem fonte vira bloqueio humano
(Constitution V; instrução do operador para N).

| Valor | Situação | Valor / derivação | Fonte |
|-------|----------|-------------------|-------|
| Tamanho do token | **Com fonte** | 32 bytes | `stack/up.sh:195` (`od -N32`, token do app) |
| Formato do token | Cálculo | 43 caracteres base64url | `ceil(32*8/6)` |
| Mínimo da credencial interna | **Com fonte** | 16 caracteres | `stack/up.sh:137` (mínimo do token do app) |
| Tamanho máximo do corpo do gateway | **Derivado** | 64 KiB | `MAX_CONTENT_CHARS = 4000` (`conversations.py:38`) × 12 bytes/ponto de código escapado |
| Tamanho do rótulo do token | **PROPOSTA com precedente** | 1 a 200 caracteres | analogia com `chat_conversations_title_check` (`0006_chat.sql`), que é de outro campo; não é fonte para o rótulo |
| Página de listagens | **Com fonte** | padrão 100, máximo 500 | `DEFAULT_PAGE`, `MAX_PAGE` (`conversations.py:39-41`) |
| Keep-alive do SSE | **Com fonte** | 15 s | `KEEPALIVE_SECONDS` (`live.py:33`) |
| Gerações simultâneas por token (FR-018) | **PROPOSTA (política; motivação com fonte)** | **1** | a constante `DEFAULT_SEARCH_MAX_CONCURRENT = 2` (`settings.py:79`) e o semáforo de busca compartilhado com a ferramenta de busca do chat (`deps.py:100-104`, `tools.py`) são FATO; o valor 1 é escolha de política (1 por token não ocupa sozinho todo o limite), NÃO derivação. Configurável (inteiro ≥ 1). Aceito pelo operador como política (dec-024) |
| `N`, respostas sem custo calculado (FR-017) | **POLÍTICA — operador (dec-024)** | **3** | nenhuma fonte externa. A spec pedia "pequeno, com fonte"; nenhuma norma, documentação ou dado do repositório fixa um número, e o operador aceitou a recomendação do agente como política (`block-002`) |
| Requisições por token e janela (FR-019) | **POLÍTICA — operador (dec-024)** | **30 por 60 s** | nenhuma fonte externa |
| Recusas por origem e janela (FR-019) | **POLÍTICA — operador (dec-024)** | **10 por 60 s** | nenhuma fonte externa |
| Validade máxima por emissão (CHK005) | **POLÍTICA — operador (dec-035)** | **90 dias**, `ARTIGO2MD_GATEWAY_MAX_VALIDITY_DAYS` | nenhuma fonte externa |
| Teto de custo máximo por emissão (CHK005) | **POLÍTICA — operador (dec-035)** | **US$ 10**, `ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD` | nenhuma fonte externa |
| Convivência mínima `/v1` com `/v2` (CHK066) | **POLÍTICA — operador (dec-035)** | **90 dias** após a publicação do `/v2` | nenhuma fonte externa |
| Fila de relatos do gateway (CHK027) | **PROPOSTA — a aceitar pelo operador** | **1000** relatos, `ARTIGO2MD_GATEWAY_REPORT_QUEUE_SIZE` | sem fonte externa; 10 vezes o lote, para absorver ~10 lotes de relatos enquanto a API está indisponível |
| Lote de `access-records` (CHK027) | **PROPOSTA — a aceitar** | **100** registros, `ARTIGO2MD_GATEWAY_REPORT_BATCH_SIZE` | derivado: registro < 512 bytes serializado, 100 × 512 = 51 200 B < 65 536 B (corpo do gateway, linha acima) |
| Intervalo de envio dos relatos | **PROPOSTA — a aceitar** | **5 s**, `ARTIGO2MD_GATEWAY_REPORT_FLUSH_SECONDS` | sem fonte externa |
| Tempo limite de conexão gateway → API (CHK062) | **PROPOSTA — a aceitar** | **5 s**, `ARTIGO2MD_GATEWAY_UPSTREAM_CONNECT_TIMEOUT` | sem fonte externa; a API está na mesma rede do compose |
| Tempo limite de leitura, rotas sem SSE (CHK062) | **PROPOSTA — a aceitar** | **10 s**, `ARTIGO2MD_GATEWAY_UPSTREAM_READ_TIMEOUT` | sem fonte externa; vale também até os cabeçalhos do SSE |
| Tempo limite de fluxo ocioso do SSE (CHK062) | **Derivado de fonte** | **45 s**, `ARTIGO2MD_GATEWAY_UPSTREAM_STREAM_IDLE_TIMEOUT` | 3 × `KEEPALIVE_SECONDS` = 15 s (`live.py:33`): três quadros `: keep-alive` seguidos ausentes indicam fluxo morto |
| `R` (teto de linhas de registro sem token) | **POLÍTICA — operador (dec-024)** | **10 000** | nenhuma fonte externa |
| `M` (origens rastreadas) e balde global | **POLÍTICA — operador (dec-024)** | **`M` = 10 000; balde global = 10 vezes o limite por origem na mesma janela (100 por 60 s)** | nenhuma fonte externa |

Sem limite global (CHK025, dec-046): o operador aceitou não haver limite global de gerações simultâneas nem de tokens ativos; o limite é por token (gerações = 1 por token).

**Nova tentativa (tarefa 1.4, dec-040, CHK062)**: `GET` de conversa e de mensagens: no máximo 1 nova tentativa, só quando a conexão
falha ou esgota o tempo de conexão ANTES de qualquer resposta (idempotente); `POST /v1/gateway-engine/conversations`,
`POST .../messages` e `POST .../access-records`: **nunca** repetidos automaticamente (criar conversa e perguntar não são
idempotentes e uma repetição poderia gerar e cobrar duas vezes; o lote de relatos que falhou fica na fila para o próximo envio).
Os itens marcados **PROPOSTA — a aceitar** acima vêm do plan sem fonte externa e não são política do operador até ele aceitar
(são padrões configuráveis; os testes injetam os seus).

Os valores marcados POLÍTICA eram recomendação do agente sem fonte externa; o operador os aceitou como política no
bloqueio `block-002` (resposta registrada em dec-024, 2026-12-08), junto com gerações simultâneas por token = 1. São padrões
de configuração (todos ajustáveis por variável de ambiente `ARTIGO2MD_GATEWAY_*`), NÃO fatos externos: contratos e testes
continuam citando as variáveis, e os testes injetam os próprios valores.

---

## Decision 11: perfil do compose, `cloudflared` e `stack/up.sh` (FR-001, FR-022, FR-024, SC-009)

**Fatos** [FONTE: `https://developers.cloudflare.com/tunnel/get-started/` e
`https://developers.cloudflare.com/tunnel/reference/run-parameters/`, lidos em 2026-12-08]:

- Comando de túnel gerenciado remotamente em Docker: `docker run cloudflare/cloudflared:latest tunnel --no-autoupdate run
  --token <TUNNEL_TOKEN>`.
- O token também é lido do ambiente: parâmetro `token`, variável `TUNNEL_TOKEN`; e de arquivo: `token-file`
  ("For remotely-managed tunnels only. Requires `2025.4.0` or later."), variável `TUNNEL_TOKEN_FILE`.
- Os comandos Docker do guia de atualização usam `--no-autoupdate` (`https://developers.cloudflare.com/tunnel/guides/update-cloudflared/`:
  `docker run --pull always cloudflare/cloudflared:latest tunnel --no-autoupdate run --token <TOKEN>`); a documentação lida não diz
  explicitamente que o autoupdate é irrelevante em Docker. O plan mantém `--no-autoupdate` (como na documentação) e imagem fixada por digest.

**Decision** [PROPOSTA]:

- Serviço `gateway` (sem perfil): mesma imagem `artigo2md-api:local`, `command` próprio
  (`uvicorn artigo2md.gateway.app:app`), usuário `10001:10001`, `read_only: true`, `cap_drop: [ALL]`,
  `security_opt: no-new-privileges`, `depends_on: api (healthy)`; ambiente SÓ com a credencial interna e a URL da API. Sem
  volume de dados, sem credenciais de banco/RabbitMQ, sem token do app, sem variáveis `ARTIGO2MD_LLM_*`. **Sem porta
  publicada no host**: o gateway é alcançável apenas pela rede do compose (pelo `cloudflared` e pelo healthcheck), o que
  cumpre FR-001 e SC-009 com folga ("zero portas publicadas fora de `127.0.0.1`"). Uma publicação opcional em
  `127.0.0.1` para teste manual fica fora desta feature (a `desktop-sharing` ou o operador decidem; precedente de opt-in:
  `stack/compose.management.yaml`).
- Serviço `cloudflared` com `profiles: ["tunnel"]`: nada sobe sem `--profile tunnel`; mesmas restrições de contêiner do `gateway`
  (`cap_drop: [ALL]`, `no-new-privileges`, sistema de arquivos somente leitura quando a imagem o permitir — a conferir na
  implementação, sem afirmar que a imagem oficial funciona assim). `command: tunnel --no-autoupdate
  run` e o token por **arquivo (`TUNNEL_TOKEN_FILE`)** (decisão do operador, tarefa 1.9.5, CHK039, dec-049: substitui a proposta
  anterior de variável `TUNNEL_TOKEN`, que ficaria no ambiente do contêiner e no `docker inspect`). O arquivo fica FORA do git (no
  diretório do usuário, fora da árvore versionada), é montado SOMENTE LEITURA no contêiner `cloudflared` (por exemplo em
  `/run/secrets/tunnel_token`, [PROPOSTA — caminho a validar]) e `TUNNEL_TOKEN_FILE` aponta para ele. **Implementação (tarefa 7.3)**: `/run/secrets/tunnel_token` adotado; a origem no host é a variável `ARTIGO2MD_TUNNEL_TOKEN_FILE` [PROPOSTA — nome nosso, sem fonte externa], com padrão para um caminho inexistente e `create_host_path: false` (sem o arquivo o Docker recusa a subida com "bind source path does not exist", observado com uma imagem substituta; um `:?` quebraria toda subida sem túnel, pois o Compose interpola serviços de perfis desligados). Imagem `cloudflare/cloudflared:2026.12.0@sha256:cfe98613e211b393c5dd7dfd7adc4d302a16d87d7601b5f193edf343cc1e0254` (conferida em 2026-12-09 pela coordenadora, block-004, dec-064). `read_only` do sistema de arquivos e healthcheck do `cloudflared` NÃO foram adotados: a imagem não foi inspecionada nem executada (o túnel real é conferência manual do operador, 7.3.6). A documentação lida diz que
  `token-file` exige `cloudflared` 2025.4.0 ou posterior (fato acima): a imagem fixada por digest (tarefa 7.3) MUST ser desta versão
  ou mais nova. Nunca na linha de comando; o conteúdo do arquivo nunca é versionado, logado nem devolvido.
  Roteamento do túnel (hostname público → `http://gateway:8000`) é configurado na conta Cloudflare do usuário (túnel
  gerenciado remotamente), o que fixa o ÚNICO destino. Como o compose não controla esse mapeamento, a task de teste
  verifica por configuração do compose que o `cloudflared` só tem a rede em que o `gateway` está e nenhum acesso a
  `postgres`, `rabbitmq` ou `api` (rede dedicada `edge` com só `gateway` e `cloudflared`; o `gateway` participa também da
  rede padrão para alcançar a API). Assim, mesmo um mapeamento errado na conta Cloudflare não alcança a API.
- `stack/up.sh`: gera `ARTIGO2MD_GATEWAY_ENGINE_KEY` quando ausente (mesmo trecho do token do app, `stack/up.sh:191-200`),
  sem imprimir o valor; o token do túnel NUNCA é gerado (vem do usuário, FR-022): `stack/up.sh` não o cria e o perfil `tunnel` só sobe quando o arquivo existe.
- Desligar o túnel = `docker compose --profile tunnel stop cloudflared` (a `desktop-sharing` orquestra); com o serviço
  parado, nenhum pedido externo chega ao gateway (US6 cenário 3).

**Alternatives considered**: túnel rápido sem conta (descartado pelo operador, clarify Q2); `cloudflared` no host
(descartado, acima); token por `--token` na linha de comando (descartado: visível em `ps`/inspeção); token por variável `TUNNEL_TOKEN` (descartado pelo operador, CHK039: fica no ambiente do contêiner).

---

## Decision 12: estrutura de código e testes (FR-026, FR-027, Princípio IV)

- API: módulo `src/artigo2md/api/gateway/` (plano de controle), rotas `src/artigo2md/api/routes/gateway_admin.py`
  (token do app) e `gateway_engine.py` (credencial interna), códigos novos em `errors.py`, dependências de autorização em
  `security.py` (`require_gateway_engine`), migração `0007_gateway.sql`, métodos novos do `Store` (`repository.py`,
  `models.py`). Refatoração SEM mudança de comportamento: extrair de `post_message` (`conversations.py:282-308`) uma função
  compartilhada para os passos 3 a 7 (conversa, ocupada, projeto arquivado, índice real, provedor, `chat.ask`), usada
  também pela rota interna, para não duplicar a ordem de validações.
- Gateway: pacote novo `src/artigo2md/gateway/` (aplicação FastAPI de borda), que importa só `fastapi`, `starlette`,
  `httpx`, biblioteca padrão e módulos próprios (e `artigo2md.api.errors`/`security` só se forem importáveis sem arrastar
  `store`/`llm`; senão, as poucas guardas necessárias são reimplementadas no pacote do gateway; a task decide com o teste
  de isolamento como árbitro).
- Testes (todos sem rede real nem Docker por padrão, FR-027): isolamento (o gateway não importa `artigo2md.llm`,
  `artigo2md.store`, `asyncpg`, `pika`, `torch`, `sentence_transformers`, `transformers`, `docling`, `pymupdf4llm`,
  como `tests/test_llm_isolation.py` e `tests/test_chat_isolation.py`); contrato × rotas (extensão de
  `tests/test_api_contract_coverage.py` e teste equivalente para o app do gateway); armazenamento só de hash; escopo e
  isolamento; só leitura (rotas de escrita ⇒ 404); recusa cruzada de tokens; custo, `unpriced`, concorrência; limites;
  registro sem conteúdo; SSE com projeção; compose por `docker compose config` sem subir nada (`tests/test_stack_files.py`
  é o precedente). Servidor de LLM falso: `tests/fake_llm.py`; guarda de rede: `tests/network_guard.py`. Roundtrip com
  stack real: opt-in `ARTIGO2MD_STACK=1`, só em projeto Compose isolado (`tests/stack_isolation.py`).

---

## Divergências registradas na implementação (tarefa 8.1.1)

Registro do que a implementação decidiu diferente ou além do texto do plan, para a revisão do operador. Nada abaixo é política
do operador; tudo é **PROPOSTA — a aceitar** até ele aceitar.

- **Validação estrutural do corpo no gateway antes de chamar a API (dec-062, tarefa 6.7)**: D2/D9 não diziam onde o corpo é
  conferido. O gateway nunca repassa o corpo do cliente (monta o interno só com campos tipados), então confere a estrutura (400/422
  por NOME de campo) antes da API. Desvio da ordem E4 a E7 do contrato: token bem formado, mas desconhecido, com corpo malformado
  recebe `400` e não `401`/`429`; a resposta não depende de o token existir, então nada vaza. Limites de domínio de `title` e
  `content` seguem só na API. Contrato externo, "Validação estrutural no gateway".
- **Variáveis do limite por origem**: D7 só dizia "configuráveis por variável de ambiente com prefixo `ARTIGO2MD_GATEWAY_`". Os nomes
  `ARTIGO2MD_GATEWAY_ORIGIN_LIMIT`, `ARTIGO2MD_GATEWAY_ORIGIN_WINDOW_SECONDS` e `ARTIGO2MD_GATEWAY_MAX_TRACKED_ORIGINS` são
  **PROPOSTA — nomes a validar** (`gateway/config.py`); os valores padrão (10, 60 s, 10 000) são os da política (dec-024).
- **Token já validado e o limite por origem (tarefa 6.5)**: D7 diz que um pedido com token já validado nunca é barrado pelo balde
  GLOBAL; a implementação estende a regra ao balde da própria origem (apresentar credencial válida não é adivinhar, e o limite de
  FR-019 é de "credencial inválida"). O gateway guarda só o digest SHA-256 do token, por no máximo `W` s e `M` entradas.
- **Agregação do relato `origin_blocked` (tarefa 6.6)**: um relato por (origem, método, rota) por janela de `W` s, com `occurrences`;
  os demais `outcome` são um relato por pedido (a API coalesce os sem token). Fila cheia descarta o MAIS ANTIGO e conta
  (`AccessReporter.dropped`; só o número vai ao log).
- **`redirect_slashes` desligado**: `/health/` e afins respondem `404 not_found` uniforme, nunca `307`.
- **`GET /health`**: `version` é `artigo2md.__version__`; `GET /health` não é relatado nem limitado; `POST /health` é rota inexistente
  (`404`, relatada como `route_not_found`).
- **Nomes de arquivo de teste**: `tests/test_gateway_origin_limiter.py` (o nome `test_gateway_limits.py` já é da tarefa 3.3).
- **SSE**: o fluxo da API é lido em BYTES (`UpstreamStream.aiter_bytes`), não em linhas: o `httpx` quebra linha também em U+2028 e
  U+0085, que o JSON de `data:` da API pode carregar. O quadro que o gateway emite usa `ensure_ascii=True`.
- **Compose**: o `gateway` repete o bloco `build` da `api` (mesma tag), para `--pull always` não tentar baixar `artigo2md-api:local`;
  `read_only` sem `tmpfs` (o serviço não grava em disco) é suposição a conferir no roundtrip real da tarefa 9.1.
