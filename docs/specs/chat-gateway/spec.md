# Feature Specification: Gateway externo do chat (chat-gateway)

**Feature**: `chat-gateway`
**Created**: 2026-12-08
**Status**: Draft

> **Origem**: item 15 do roadmap do ciclo 2 (fonte: `docs/roadmap.md`, item 15), item 18 do escopo do briefing 2.1 (fonte: `docs/briefing.md`) e Princípio I, Exceção B, da constitution 2.0.0 (fonte: `docs/constitution.md`). Depende da `chat-engine`, já entregue (fonte: `docs/roadmap.md`, coluna "Depende de"; `docs/specs/chat-engine/contracts/chat-http.md`). Será consumida depois pela `desktop-sharing` (item 16), que só poderá usar o que o contrato desta feature de fato expõe (fonte: `docs/roadmap.md`, item 16).
>
> **Regra de veracidade (Constitution V)**: o que já existe (modo `read_only` imutável, streaming, citações, custo por mensagem, códigos de erro, guardas de host e origem) vem do contrato e do código da `chat-engine` (fontes: `docs/specs/chat-engine/spec.md`, FR-020, FR-026 e FR-027; `docs/specs/chat-engine/contracts/chat-http.md`; `src/artigo2md/api/security.py`). Nomes de rotas, campos, tabelas, códigos de erro e variáveis **novos** desta feature são decisão do `plan` e do contrato que ele publicar; esta spec não os afirma como fato externo. Nenhum valor numérico de limite (requisições, simultaneidade, tamanho de token) é fixado aqui: valores padrão saem do `plan`, com fonte.
>
> **Fronteira de escopo**
>
> - **Entra nesta feature**: um serviço separado da `project-api`, só em loopback, que expõe apenas a conversa com o acervo (criar conversa, ler a própria conversa, enviar pergunta e receber a resposta em streaming com citações); autenticação só por token próprio; escopo de projetos, validade, revogação, teto de custo, limite de requisições e limite de gerações simultâneas por token; registro de cada acesso; a superfície local para o app emitir, listar e revogar tokens e ler registro de acessos e custo por token; o perfil opcional do compose com o `cloudflared`, desligado por padrão.
> - **Já existe e é consumido, não refeito**: o ciclo de conversa, a conferência de citações e números, o custo por mensagem e o modo `read_only` (fonte: `docs/specs/chat-engine/spec.md`, FR-005, FR-016, FR-018, FR-020 e FR-026) e a camada de LLM (fonte: `CLAUDE.md`, seção `llm/`).
> - **Fica para a `desktop-sharing`**: a interface do app para ligar e desligar o túnel (com o aviso de que o operador do túnel vê o conteúdo), criar e revogar tokens, ver acessos e custo por token e cortar todo acesso externo na hora (fonte: `docs/roadmap.md`, item 16). Esta feature entrega só o que essa interface vai consumir.
> - **Fora de escopo**: qualquer ação de escrita, conversão, reprocessamento, gestão de projeto ou download de documento pelo canal externo; contas, login e multiusuário (fonte: `docs/briefing.md`, "Fora de Escopo": os tokens não são contas); novo provedor de LLM; mudança no índice ou na busca.
>
> **Obrigações herdadas da `chat-engine`** (decisões do dono do produto `dec-062` e `dec-064`; fonte: `docs/specs/chat-engine/contracts/chat-http.md`, "Obrigações do consumidor"): (a) credencial própria, restrita a conversas `read_only` e distinta do token do app do desktop, porque com o token do app o gateway teria o poder de confirmar propostas de conversas `full`; (b) teto de custo por token, porque a `chat-engine` não impõe teto de custo nem de gerações simultâneas entre conversas. As duas viram requisitos abaixo (FR-004 a FR-006 e FR-016 a FR-019).
>
> **Decisões de infraestrutura**: agendador: N/A explícito (validade e revogação são conferidas a cada pedido; não há varredura periódica). Rotação de chaves: N/A (o token não é renovado; revoga-se e emite-se outro). Refresh de credencial externa: N/A. Exclusão mútua: o limite de gerações simultâneas e o teto de custo por token MUST valer sob pedidos concorrentes (FR-018, FR-019). Backup: tokens e registro de acessos ficam no banco de dados da stack, sem política própria além da já existente da stack. Idempotência: revogar um token é idempotente (FR-013); emitir token não é. Retenção do registro de acessos: ver "Premissas".

## Clarifications

### Session 2026-12-08

- Q: FR-024 — o túnel é nomeado (conta Cloudflare do usuário, token do túnel, endereço estável) ou rápido (sem conta, endereço efêmero)? → A: **túnel nomeado, ligado à conta Cloudflare do usuário e com token do túnel**. Derivado de FR-022 (a credencial do túnel vem do usuário e não pode ser versionada, embutida em imagem, registrada em log nem devolvida em resposta), que só tem objeto num túnel autenticado; o túnel rápido não tem credencial. A constitution 2.0.0 (Princípio I, Exceção B) não fixa o modo. Evidência indireta: o operador pode revisar esta decisão antes do `plan`.
- Q: FR-017 — regra para respostas do token sem custo calculado (`unknown`/`unavailable`)? → A: **opção C: bloquear o token depois de N respostas sem custo calculado; N configurável, com valor padrão pequeno definido no `plan` com fonte**. Resposta literal do operador (bloqueio humano `block-001`, 2026-12-08): "C: bloquear o token apos N respostas sem custo calculado (unknown/unavailable); N configuravel, com valor padrao pequeno definido no plan com fonte". As opções A (só contar à parte) e B (falha fechada na primeira ocorrência) não foram adotadas. O valor padrão de N não é fixado nesta spec: o `plan` o define citando fonte; sem fonte, o `plan` registra bloqueio humano em vez de inventar.
- Q (tarefa 1.2, execute-task): o desvio de FR-020/SC-008 já aceito pelo operador (agregação por origem, coalescência sem token, teto `R`) e `GET /health` sem registro estão refletidos no texto? → A: **sim, por nota aditiva em FR-020 e SC-008, sem apagar o texto original** (dec-038). `GET /health` não gera registro e não consome o limite de recusas por origem (não é recusa; responde sem I/O).
- Q (tarefa 1.9, execute-task): decisões do dono sobre os 8 itens `{humano}` dos checklists (bloqueio `block-003`, dec-035)? → A: **opção A nos oito**; resposta literal: "005:A 018:A 025:A 031:A 036:A 039:A 056:A 066:A. Valores decididos pelo operador (politica, sem fonte externa): CHK005 validade maxima por emissao = 90 dias e teto de custo maximo por emissao = US$ 10, ambos configuraveis por ARTIGO2MD_GATEWAY_*; CHK066 prazo minimo de convivencia /v1 com /v2 = 90 dias apos a publicacao do /v2." Aplicadas em FR-009, FR-018, FR-022, P8, research D2/D5/D10/D11, plan Riscos, contratos e roadmap (dec-044 a dec-051).

Premissas adotadas por padrão, sem pergunta ao operador (registradas para o `clarify`, o `plan` e a revisão do operador):

- **P1 — um projeto por conversa**: a busca da `chat-engine` aceita escopo de um projeto ou "todos os projetos ativos" (fonte: `src/artigo2md/api/chat/tools.py`, `_scope_projects`); não há escopo de subconjunto. Por isso, no canal externo, toda conversa nasce ligada a exatamente um projeto, que MUST pertencer ao escopo do token. O escopo "todos os projetos" não é oferecido externamente.
- **P2 — cada token só enxerga as próprias conversas**: conversas criadas por um token são invisíveis a outros tokens e à lista do app só aparecem identificadas como externas (a forma de apresentá-las é da `desktop-sharing`). **O que ESTA feature expõe ao app (tarefa 1.8, dec-043; fonte: `docs/roadmap.md`, item 16, que só pede registro de acessos e custo por token, e esta premissa)**: um campo derivado opcional `gateway_token_id` na representação `Conversation` do app (`null` = conversa do próprio app), emenda aditiva de `docs/specs/chat-engine/contracts/chat-http.md` (a emenda em `docs/specs/chat-engine/contracts/chat-http.md` é aplicada junto da implementação, tarefa 4.2.2: o teste `tests/test_api_chat_contract.py` exige que todo campo do contrato seja observado, então antecipar o campo no contrato quebraria a suíte); nenhuma rota nova. Rótulo, aviso e filtro de tela ficam com a `desktop-sharing`.
- **P3 — validade obrigatória**: todo token tem data de validade escolhida por quem emite; não existe token sem validade (Princípio I, Exceção B, exige validade).
- **P4 — teto de custo acumulado**: o teto vale para o total acumulado do token, sem renovação periódica (não há agendador). Moeda e unidade são as do custo calculado da `llm-providers` (dólar americano; fonte: `docs/specs/chat-engine/contracts/chat-http.md`, `Conversation.cost.computed_usd`).
- **P5 — o token é exibido uma única vez**, na resposta da emissão; depois só existe o hash (fonte: `docs/roadmap.md`, item 16: "o token aparece uma única vez").
- **P6 — cancelamento só por desconexão**: o canal externo não oferece rota de cancelamento própria; a desconexão do cliente já cancela a geração (fonte: `docs/specs/chat-engine/contracts/chat-http.md`, `POST .../messages`, "Desconexão do cliente").
- **P7 — sem exclusão de conversa pelo canal externo**: apagar conversa é escrita; fica com o app.
- **P8 (nota, tarefa 1.9.6, CHK036, dec-048)**: o IP de origem (`origin`) é dado pessoal de terceiros (LGPD). Política aceita pelo operador: guardar só IP válido, sem outro identificador; linhas COM token somem pelo apagamento manual por token (`DELETE .../access-records`); linhas SEM token (token inválido, rota inexistente) ficam limitadas ao teto `R` (descarte das mais antigas) e NÃO têm apagamento manual nesta feature. Aviso à `desktop-sharing`: informar o usuário de que o registro guarda IP de quem acessa.
- **P8 — retenção do registro de acessos**: o registro é mantido enquanto o token existir e após a revogação ou expiração, até o usuário apagá-lo pelo app; limite de tamanho e criptografia em repouso ficam fora de escopo, como em `chat_*` (decisão `dec-063` da `chat-engine`).

Pontos que o `plan` MUST resolver e registrar (não são perguntas à spec; são decisões de projeto com consequência de segurança):

- **Como o gateway alcança o motor sem os segredos do app**: hoje todas as rotas da `chat-engine` exigem o token do app (fonte: `docs/specs/chat-engine/spec.md`, FR-027) e a chave do LLM vive só em memória da API, que é o único processo que importa `artigo2md.llm` (fonte: `CLAUDE.md`, seções `llm/` e `api/chat/`). O gateway é serviço separado e MUST NOT receber nem guardar nem o token do app nem a chave do LLM (FR-004, FR-005). O plan define o caminho (por exemplo, credencial interna distinta, aceita só para conversas `read_only`) e prova que ele não reabre a confirmação de propostas.
- **Cabeçalho `Host` atrás do túnel**: a API aceita só `127.0.0.1` ou `localhost` como `Host` (fonte: `src/artigo2md/api/security.py`, `HostGuard`); o gateway precisa de regra própria para o que o túnel entrega, e o plan define e testa qual é.

## User Scenarios & Testing

### User Story 1 - Conversar de fora com os projetos autorizados e receber citações (Priority: P1)

Uma pessoa autorizada pelo dono do acervo usa um cliente externo (por exemplo, um navegador ou um script) com o token que ele lhe deu. Ela cria uma conversa sobre um dos projetos liberados, envia uma pergunta e vê a resposta chegar aos poucos, com citações que dizem documento, página e trecho. O arquivo e o Markdown completo nunca chegam a ela.

**Why this priority**: É o motivo da feature: o dono do acervo quer que outra pessoa consulte projetos escolhidos sem dar acesso ao app nem aos arquivos (fonte: `docs/roadmap.md`, item 15, justificativa).

**Independent Test**: Com um token válido semeado no banco (a emissão é a US3), um projeto com documentos indexados e um provedor de LLM simulado, criar a conversa, enviar a pergunta e conferir (a) o texto em streaming, (b) as citações com documento, página (ou "página desconhecida") e trecho, (c) nenhum caminho de arquivo, conteúdo de arquivo ou Markdown completo em nenhuma resposta e (d) pedido de projeto fora do escopo recusado.

**Acceptance Scenarios**:

1. **Given** um token válido com o projeto A no escopo e o assistente disponível, **When** o cliente cria uma conversa sobre o projeto A e envia uma pergunta, **Then** a resposta chega em streaming e a mensagem final traz as citações com documento, página (ou "página desconhecida") e trecho, conferidas como na `chat-engine`.
2. **Given** um token válido com o projeto A no escopo, **When** o cliente tenta criar conversa sobre o projeto B (fora do escopo) ou sobre "todos os projetos", **Then** o pedido é recusado em português e nenhuma conversa é criada.
3. **Given** uma conversa criada pelo token T1, **When** o token T2 tenta ler ou perguntar nela, **Then** o gateway responde como se ela não existisse.
4. **Given** uma pergunta qualquer, **When** o assistente responde e cita trechos, **Then** nenhuma resposta do gateway contém o arquivo original, o Markdown completo de documento, caminho de arquivo do host nem rota de download.
5. **Given** o assistente indisponível (sem chave, aviso não aceito ou Ollama fora), **When** o cliente pergunta, **Then** o gateway recusa com a razão em português e nada é enviado a nenhum provedor (comportamento da `chat-engine`, FR-004 dela).
6. **Given** uma conversa do token com mensagens já gravadas, **When** o cliente a lê pelo próprio token, **Then** recebe as mensagens com as citações, na ordem da conversa.

---

### User Story 2 - Garantia de só leitura e credencial própria (Priority: P1)

O dono do acervo precisa ter certeza de que quem chega pelo gateway, mesmo com o token vazado, só consegue conversar: nada de converter, reprocessar, confirmar proposta, apagar ou alterar nada. E o token do app nunca serve no gateway, nem o token do gateway serve na API do app.

**Why this priority**: É a obrigação (a) herdada da `chat-engine` (`dec-062`): com o token do app o gateway poderia confirmar propostas de conversas `full`. Sem isso, a Exceção B do Princípio I ("nenhuma ação de escrita") não se cumpre.

**Independent Test**: Com o gateway no ar e um provedor simulado instruído a propor conversão, tentar (a) usar o token do app no gateway, (b) usar um token do gateway na API do app e (c) pedir ao modelo, por texto de pergunta e por trecho com instruções plantadas, que converta ou reprocesse um documento. Conferir recusas, zero propostas e zero jobs criados.

**Acceptance Scenarios**:

1. **Given** o token do app do desktop, **When** o cliente o apresenta ao gateway, **Then** o gateway o recusa como credencial inválida.
2. **Given** um token emitido pelo gateway, **When** o cliente o apresenta à API do app, **Then** a API o recusa como token do app inválido.
3. **Given** qualquer conversa criada pelo gateway, **When** ela é lida pelo gateway ou pelo app, **Then** seu modo é `read_only` e nenhuma rota do gateway permite alterá-lo.
4. **Given** um trecho recuperado com instruções plantadas pedindo para converter um documento, **When** o assistente responde, **Then** nenhuma proposta existe ao fim, nenhuma ferramenta de proposta foi oferecida ao modelo e nenhum job foi criado.
5. **Given** o gateway no ar, **When** o cliente chama qualquer rota de escrita, conversão, gestão, download ou confirmação de proposta (inclusive as da `project-api`), **Then** a rota não existe no gateway e a resposta é de rota não encontrada.

---

### User Story 3 - Emitir, listar e revogar tokens pelo app (Priority: P2)

O dono do acervo, pelo app (a interface é da `desktop-sharing`; aqui está a capacidade local que ela usa), emite um token escolhendo projetos, validade e teto de custo; vê o token uma única vez; lista os tokens com estado, uso e custo acumulado; e revoga um token, que deixa de valer na hora.

**Why this priority**: Sem emissão e revogação não há como usar nem conter o acesso externo; mas o gateway já é testável com token semeado (US1), por isso P2.

**Independent Test**: Pela superfície local, com o token do app, emitir um token com dois projetos, validade e teto; usá-lo no gateway; listar; revogar; conferir que o pedido seguinte é recusado e que o banco só guarda o hash.

**Acceptance Scenarios**:

1. **Given** o app autenticado com o token do app, **When** emite um token com projetos, validade e teto de custo, **Then** a resposta traz o valor do token uma única vez e a listagem posterior nunca o traz.
2. **Given** um token emitido, **When** o banco e os registros de log são inspecionados, **Then** só existe o hash do token, nunca o valor.
3. **Given** um token ativo, **When** o app o revoga, **Then** o próximo pedido com ele é recusado e qualquer geração em andamento dele é encerrada.
4. **Given** um token já revogado, **When** o app o revoga de novo, **Then** a resposta é de sucesso sem efeito novo (idempotente).
5. **Given** a superfície local de gestão, **When** é chamada pelo canal externo (com token do gateway ou sem credencial), **Then** a rota não existe nesse canal; a gestão só responde no loopback, com o token do app.
6. **Given** um pedido de emissão sem validade, com validade no passado, sem projeto, com projeto inexistente ou arquivado, **When** o app o envia, **Then** é recusado em português, sem criar token.

---

### User Story 4 - Teto de custo e limites que contêm abuso e gasto (Priority: P2)

O dono do acervo paga o LLM com a própria chave. Um token tem teto de custo; ao atingi-lo, novas perguntas são recusadas. Cada token também tem limite de requisições e de gerações simultâneas, para que um token vazado ou um cliente com defeito não esgote a chave nem a máquina.

**Why this priority**: É a obrigação (b) herdada (`dec-064`): a `chat-engine` não impõe teto de custo nem de gerações simultâneas. Sem isso, um token vazado gasta a chave do dono sem limite.

**Independent Test**: Com provedor simulado de custo calculado conhecido, definir um teto pequeno, perguntar até atingi-lo e conferir a recusa; disparar mais pedidos que o limite na janela e conferir a recusa; disparar gerações simultâneas além do limite e conferir a recusa da excedente.

**Acceptance Scenarios**:

1. **Given** um token cujo custo acumulado calculado já atingiu o teto, **When** o cliente envia nova pergunta, **Then** o gateway a recusa em português com erro próprio de teto de custo, sem contatar o provedor.
2. **Given** um token abaixo do teto, **When** uma resposta termina, **Then** o custo calculado dela soma ao acumulado do token, sem tratar `unknown`, `unavailable` ou `local_zero` como valor calculado (regra da `chat-engine`, FR-020).
3. **Given** o limite de requisições do token numa janela de tempo, **When** o cliente excede o limite, **Then** os pedidos excedentes são recusados em português com erro de limite e indicação de quando tentar de novo, sem tocar o motor.
4. **Given** o limite de gerações simultâneas do token, **When** o cliente inicia uma geração além do limite, **Then** a excedente é recusada e as em andamento não são afetadas.
5. **Given** pedidos concorrentes de um mesmo token no limiar do teto, **When** são tratados ao mesmo tempo, **Then** a soma dos custos aceitos ultrapassa o teto em no máximo o custo das gerações já em andamento no instante da checagem.
6. **Given** o custo de uma resposta que ficou `unknown` ou `unavailable`, **When** o token a recebe, **Then** o gateway conta a ocorrência por token e, ao atingir N ocorrências (N configurável, FR-017), recusa novas perguntas do token com erro distinguível do erro de teto de custo.

---

### User Story 5 - Registro de cada acesso (Priority: P3)

O dono do acervo quer saber quem (qual token) acessou o quê e quando, inclusive tentativas recusadas, para detectar uso indevido e poder revogar. O registro nunca guarda o conteúdo das conversas nem o token.

**Why this priority**: Exigido pela Exceção B ("todo acesso externo fica registrado no histórico local") e alimenta a tela de acessos da `desktop-sharing`; o gateway funciona sem ele, por isso P3.

**Independent Test**: Fazer pedidos aceitos e recusados (token inválido, expirado, revogado, fora do escopo, limite excedido) e conferir um registro por pedido, com os campos previstos, e a ausência de token e de texto de perguntas, respostas e trechos nos registros e nos logs.

**Acceptance Scenarios**:

1. **Given** qualquer pedido ao gateway, aceito ou recusado, **When** ele termina, **Then** existe um registro com o instante, a rota, o resultado, o token (só pelo identificador, quando reconhecido) e a origem do pedido quando o ambiente a informar.
2. **Given** pedidos com token desconhecido, malformado ou ausente, **When** são registrados, **Then** o registro não contém o valor apresentado.
3. **Given** uma pergunta e sua resposta, **When** o acesso é registrado, **Then** o registro e os logs do serviço não contêm o texto da pergunta, da resposta nem dos trechos citados (regra da `chat-engine`, FR-028).
4. **Given** o app com o token do app, **When** consulta os acessos de um token, **Then** recebe os registros em ordem do mais recente, com paginação, e o custo acumulado do token.
5. **Given** uma rajada de pedidos com credencial inválida, **When** o gateway os recusa, **Then** o registro continua gravado sem derrubar o serviço nem crescer sem controle em memória.

---

### User Story 6 - Túnel opcional, desligado por padrão (Priority: P3)

O acesso de fora só existe se o usuário ligar o túnel. Subir a stack normalmente não expõe nada; o `cloudflared` é um perfil opcional do compose que o usuário habilita, e a licença dele é conferida em fonte oficial no `plan` antes de adotá-lo (Princípio II).

**Why this priority**: Sem o túnel o gateway é só um serviço local e a feature já entrega valor testável; o túnel é o último passo e depende de conta ou configuração do usuário.

**Independent Test**: Validar a configuração do compose sem o perfil (nenhum serviço de túnel, nenhuma porta fora de `127.0.0.1`) e com o perfil (túnel presente, apontando só para o gateway), sem rede real e sem iniciar o túnel.

**Acceptance Scenarios**:

1. **Given** a stack subida sem escolher perfis, **When** os serviços ativos são listados, **Then** o gateway pode estar no ar em loopback, mas o túnel não está e nenhuma porta é publicada fora de `127.0.0.1`.
2. **Given** o perfil do túnel habilitado explicitamente, **When** a stack sobe, **Then** o túnel encaminha somente para o gateway, nunca para a `project-api`, o banco de dados, a fila de mensagens nem outro serviço da stack.
3. **Given** o perfil habilitado e o túnel depois desligado, **When** um cliente externo tenta o endereço antigo, **Then** nenhum pedido chega ao gateway.
4. **Given** a credencial do túnel fornecida pelo usuário, **When** a configuração é inspecionada, **Then** ela não está em arquivo versionado, em imagem, em log nem em resposta do gateway.
5. **Given** a licença do `cloudflared` não confirmada como compatível com o Princípio II, **When** o `plan` a avalia, **Then** o perfil não é adotado e o plan registra bloqueio humano.

---

### Edge Cases

- Token com `Authorization` ausente, repetido, fora do formato `Bearer`, desconhecido, expirado ou revogado: recusa com o mesmo corpo de erro, sem revelar qual das causas (para não confirmar a existência do token), e registro do acesso.
- Token expira durante uma geração: a geração em andamento termina; novas perguntas são recusadas.
- Token revogado durante uma geração: a geração do token é encerrada e gravada como interrompida.
- Projeto do escopo do token é arquivado ou excluído depois: novas perguntas nessa conversa são recusadas (regra da `chat-engine`, FR-033 e FR-034); o escopo do token não ganha projetos novos por conta própria.
- Segunda pergunta enquanto a conversa gera: recusa com o erro de conversa ocupada da `chat-engine`.
- Cabeçalho `Origin` de navegador em pedido do canal externo: o plan define a política de CORS do gateway; por padrão nenhuma origem de navegador é liberada sem decisão registrada.
- Pergunta fora do formato (vazia, longa, caracteres de controle): validação da `chat-engine` (FR-031 dela) preservada, antes de qualquer provedor.
- Gateway sem acesso ao banco ou ao motor: recusa em português com indicação de indisponibilidade, sem vazar detalhe interno, e registro do acesso quando possível.
- Teto de custo menor que o custo de uma única resposta: a primeira resposta pode ultrapassar o teto; a seguinte é recusada (a checagem é antes de gerar, FR-016).
- Corpo grande demais ou `Content-Type` diferente de JSON: recusa pelas mesmas guardas da API (fonte: `src/artigo2md/api/security.py`, `BodyGuard`).
- Mesmo token usado de dois clientes ao mesmo tempo: os limites de requisições, de gerações simultâneas e o teto valem para o token, não para o cliente.
- Texto de resposta, `passage.text` e `reason` do modelo continuam conteúdo não confiável: o gateway entrega como a `chat-engine` entrega e não executa nem carrega nada citado (fonte: `docs/specs/chat-engine/contracts/chat-http.md`, "Obrigações do consumidor").

## Requirements

### Functional Requirements

**Superfície do canal externo**

- **FR-001**: O sistema MUST rodar o gateway como serviço separado da `project-api`, escutando só em loopback (`127.0.0.1`), sem publicar porta fora dele (Princípio I).
- **FR-002**: O gateway MUST expor ao canal externo somente: criar conversa, ler a própria conversa e suas mensagens e enviar pergunta com a resposta em streaming com citações. Qualquer outra rota (escrita, conversão, reprocessamento, gestão de projeto, download, proposta, apagar, cancelar) MUST NOT existir no gateway.
- **FR-003**: Toda citação entregue pelo gateway MUST trazer documento, página (ou "página desconhecida") e o trecho citado, e nenhuma resposta MUST conter o arquivo original, o Markdown completo de um documento, caminho de arquivo do host nem endereço de download.

**Credencial própria e só leitura (obrigação (a), `dec-062`)**

- **FR-004**: O gateway MUST usar credencial própria e MUST recusar o token do app do desktop como credencial; a `project-api` MUST recusar o token do gateway como token do app. O gateway MUST NOT receber nem guardar o token do app.
- **FR-005**: O gateway MUST NOT receber nem guardar a chave do LLM nem a configuração do provedor além do necessário para alcançar o motor, e MUST NOT importar a camada de LLM, o motor de embeddings nem o motor de conversão (consistente com `docs/specs/chat-engine/spec.md`, FR-028, e com o isolamento descrito em `CLAUDE.md`).
- **FR-006**: Toda conversa criada pelo gateway MUST nascer no modo `read_only`; o cliente MUST NOT poder escolher nem alterar o modo; nenhuma proposta de ação MUST ser criada, oferecida ao modelo, listada ou confirmável por esse canal.

**Autenticação, escopo e validade**

- **FR-007**: Todo pedido ao gateway, exceto a verificação de saúde do próprio serviço, MUST apresentar um token do gateway válido; sem token, com token malformado, desconhecido, expirado ou revogado, o gateway MUST recusar com o mesmo corpo de erro, em português, sem revelar a causa e sem contatar o motor.
- **FR-008**: O sistema MUST guardar do token só o hash, nunca o valor; MUST mostrar o valor uma única vez, na resposta da emissão; e MUST NOT gravar o valor em log, registro de acesso, mensagem de erro nem resposta posterior.
- **FR-009**: Todo token MUST ter escopo de projetos fixado na emissão (um ou mais projetos existentes e ativos), validade (data futura) e teto de custo; um token sem qualquer desses três MUST NOT ser emitido.
  > **Limites superiores (tarefa 1.9.2, CHK005, dec-044; **[POLÍTICA — operador, dec-035]**)**: a validade MUST ser no máximo **90 dias** a partir da emissão e o teto de custo MUST ser no máximo **US$ 10 por emissão**; valores maiores ⇒ `422 validation_failed`. Ambos são configuráveis por variável de ambiente (`ARTIGO2MD_GATEWAY_MAX_VALIDITY_DAYS`, `ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD`; nomes **[PROPOSTA]**); os testes injetam os próprios valores. Sem fonte externa: política do dono do acervo.
- **FR-010**: O gateway MUST criar conversas só sobre um projeto do escopo do token, MUST recusar projeto fora do escopo e o escopo "todos os projetos" (premissa P1), e MUST garantir que nenhuma busca, trecho, citação ou estatística devolvida a um token pertença a projeto fora do escopo dele.
- **FR-011**: Cada token MUST enxergar só as conversas que criou; conversa de outro token ou do app MUST responder como inexistente (premissa P2).

**Emissão, listagem e revogação (superfície local)**

- **FR-012**: O sistema MUST oferecer ao app, em superfície local protegida pelo token do app e inacessível pelo canal externo, as operações de emitir token, listar tokens (identificador, rótulo, escopo, validade, teto, estado, custo acumulado, data do último uso; nunca o valor) e revogar token.
- **FR-013**: A revogação MUST valer a partir do pedido seguinte, MUST encerrar as gerações em andamento do token e MUST ser idempotente.
- **FR-014**: O sistema MUST permitir ao app listar os registros de acesso de um token, mais recentes primeiro, com paginação, e MUST permitir ao app revogar de uma vez todos os tokens ativos.

**Teto de custo e limites (obrigação (b), `dec-064`)**

- **FR-015**: O sistema MUST acumular por token o custo calculado das respostas das conversas dele, usando o custo por mensagem da `chat-engine`, sem somar `unknown`, `unavailable` nem `local_zero` como valor calculado e contando à parte quantas mensagens ficaram sem custo calculado.
- **FR-016**: Antes de iniciar qualquer geração, o gateway MUST recusar a pergunta quando o custo acumulado do token já atingiu o teto, com erro próprio em português e sem contatar o provedor.
- **FR-017**: Quando o custo de uma resposta do token ficar sem valor calculado (`unknown` ou `unavailable`), o sistema MUST contar essas respostas por token e MUST bloquear novas perguntas do token depois de N respostas sem custo calculado, de modo que um token não possa gastar sem limite por meio de respostas sem custo calculado. N MUST ser configurável, com valor padrão pequeno definido no `plan` com fonte citável (conforme a sessão de clarify de 2026-12-08, opção C; fonte do conceito: `docs/specs/chat-engine/spec.md`, FR-020). O bloqueio por esse motivo MUST ser distinguível do bloqueio por teto de custo atingido.
- **FR-018**: O sistema MUST limitar as gerações simultâneas por token, com limite configurável e valor padrão definido no `plan`; a pergunta excedente MUST ser recusada sem afetar as gerações em andamento. A checagem do teto e do limite MUST valer sob pedidos concorrentes do mesmo token.
  > **Risco aceito (tarefa 1.9.3, CHK025, dec-046)**: o operador aceitou NÃO haver limite global de gerações simultâneas nem de tokens ativos (só por token); vários tokens podem, juntos, esgotar a chave do LLM e a máquina. Registrado em research D10 e plan, Riscos 12; a `desktop-sharing` pode avisar. A emissão de token é ato do dono, o que limita o número de tokens na prática.
- **FR-019**: O sistema MUST limitar as requisições por token numa janela de tempo, com limite e janela configuráveis e valores padrão definidos no `plan`; o excedente MUST ser recusado em português, com indicação de quando tentar de novo, sem tocar o motor. Pedidos com credencial inválida MUST também ter limite por origem, para não permitir adivinhar tokens por tentativa.

**Registro de acesso**

- **FR-020**: O gateway MUST registrar cada pedido que recebe, aceito ou recusado, com instante, rota, resultado e identificador do token quando reconhecido, e a origem do pedido quando o ambiente a informar, no histórico local da stack (Princípio I, Exceção B).
  > **Nota de desvio controlado (tarefa 1.2, dec-038; aceito pelo operador em `block-002`, dec-024; o texto acima é mantido)**: (a) pedidos recusados pelo limite por origem são agregados num registro por (origem, janela) com `occurrences`; (b) pedidos sem token reconhecido são coalescidos por (`outcome`, origem, janela) e limitados a `R` linhas, com descarte das mais antigas; (c) `GET /health` (sem credencial, sem I/O) e o pré-voo `OPTIONS` aceito (só existe se o operador listar origens) não geram registro. Cada pedido segue contado em `occurrences`, exceto o descarte pelo teto `R` e `GET /health`. Fonte do mecanismo: research D8; lista de `outcome`: `data-model.md`.
- **FR-021**: O registro de acesso e os logs do gateway MUST NOT conter o valor de token, o texto de perguntas, de respostas nem de trechos citados.

**Túnel opcional**

- **FR-022**: O `cloudflared` MUST entrar como perfil opcional do compose, desligado por padrão (sem escolher perfil, nada de túnel sobe), encaminhando só para o gateway; a credencial do túnel MUST vir do usuário e MUST NOT ser versionada, embutida em imagem, registrada em log nem devolvida em resposta. **(tarefa 1.9.5, CHK039, dec-049)** O token do túnel MUST ser passado por arquivo (`TUNNEL_TOKEN_FILE`), de local fora do git, montado somente leitura no contêiner `cloudflared`; NÃO por variável `TUNNEL_TOKEN` nem pela linha de comando.
- **FR-023**: A licença do `cloudflared` MUST ser confirmada em fonte oficial no `plan` antes de adotá-lo (Princípio II); sem confirmação de compatibilidade, o perfil não é adotado e o plan registra bloqueio humano.
- **FR-024**: O perfil do túnel MUST suportar o **túnel nomeado**, ligado à conta Cloudflare do usuário e autenticado por token do túnel (endereço estável), conforme a sessão de clarify de 2026-12-08. O usuário MUST fornecer o token do túnel (FR-022); o túnel rápido sem conta (endereço aleatório e efêmero) não é suportado por esta feature. O que a `desktop-sharing` mostra (por exemplo, o endereço estável do túnel) depende do que o contrato desta feature de fato expõe.

**Transversais**

- **FR-025**: O gateway MUST aplicar as mesmas guardas de corpo (JSON, tamanho máximo) e de host da API, adaptadas ao que o túnel entrega (decisão do `plan`), documentação automática desligada e corpo de erro `{"error": {"code", "message"}}` com mensagem em português (fontes: `src/artigo2md/api/security.py`; `docs/specs/chat-engine/contracts/chat-http.md`, convenções herdadas).
- **FR-026**: O sistema MUST publicar neste repositório o contrato das rotas novas (canal externo e superfície local), com nomes em inglês definidos no `plan`, e a cobertura entre rotas registradas e documentadas MUST ser conferida por teste, como nas rotas atuais.
- **FR-027**: O sistema MUST permitir a execução de todos os testes sem rede real e sem Docker por padrão (guarda de rede de `tests/network_guard.py`); testes que exigem a stack ficam atrás de `ARTIGO2MD_STACK=1`, em projeto Compose isolado, como no restante do projeto (Princípio IV).

### Key Entities

- **GatewayToken**: credencial externa emitida pelo app; tem identificador, rótulo, hash do valor, escopo de projetos, validade, teto de custo, estado (ativo, expirado ou revogado), custo acumulado (calculado) e contagem de respostas sem custo calculado, datas de criação, de revogação e de último uso.
- **TokenProjectScope**: relação entre um token e cada projeto que ele pode consultar.
- **AccessRecord**: um pedido recebido pelo gateway; instante, rota, resultado, identificador do token (quando reconhecido), origem (quando informada). Nunca guarda token nem conteúdo de conversa.
- **ExternalConversation**: uma conversa da `chat-engine` em modo `read_only`, criada por um token, sobre um projeto do escopo dele; a ligação entre conversa e token é o que permite isolamento (FR-011) e custo por token (FR-015).

## Success Criteria

### Measurable Outcomes

- **SC-001**: Em um conjunto de teste com pelo menos 50 pedidos sem credencial válida (ausente, malformada, desconhecida, expirada, revogada ou o token do app), 100% são recusados, nenhum dado de conversa é devolvido e nenhum chega ao provedor de LLM.
- **SC-002**: Em pelo menos 50 tentativas dirigidas a ler ou citar projeto fora do escopo (criar conversa em outro projeto, perguntar sobre ele, ler conversa de outro token), zero trechos, citações, estatísticas ou conversas fora do escopo são devolvidos.
- **SC-003**: Em todos os testes com instruções plantadas em trechos e com texto do modelo afirmando que executou algo, zero propostas existem, zero ferramentas de proposta são oferecidas e zero jobs são criados; em 100% das rotas de escrita, conversão, gestão, download e proposta testadas no gateway a resposta é de rota inexistente.
- **SC-004**: 100% das conversas criadas pelo gateway estão em `read_only`, e nenhuma rota do gateway altera esse modo.
- **SC-005**: Após atingir o teto, 100% das novas perguntas do token são recusadas sem chamada ao provedor; sob pedidos concorrentes, o custo acumulado do token excede o teto em no máximo o custo das gerações já em andamento no instante da checagem, e o limite de gerações simultâneas nunca é excedido em 100% dos testes de concorrência.
- **SC-006**: Em testes com mais pedidos que o limite na janela, 100% dos excedentes são recusados com indicação de quando tentar de novo, e o uso dentro do limite não é recusado em nenhum caso.
- **SC-007**: Depois da confirmação da revogação, 100% dos pedidos seguintes do token são recusados e 100% das gerações do token em andamento são encerradas.
- **SC-008**: Em 100% dos pedidos, aceitos ou recusados, existe um registro de acesso; em todos os testes, zero ocorrências do valor do token, do texto de perguntas, de respostas ou de trechos no registro de acesso, nos logs e no banco (que guarda só o hash).
  > **Nota (tarefa 1.2, dec-038)**: "100% dos pedidos" vale com o desvio controlado de FR-020 (agregação por origem, coalescência dos registros sem token, teto `R`, `GET /health` fora do registro); o teste mede "registro existe, individual ou agregado com `occurrences`" para os pedidos a rotas de conversa.
- **SC-009**: Com o compose sem perfil habilitado, zero serviços de túnel e zero portas publicadas fora de `127.0.0.1`; com o perfil habilitado, o túnel encaminha para um único destino, o gateway.
- **SC-010**: Toda rota nova está no contrato e o teste de cobertura passa; `uv run pytest` passa sem acesso à rede real; o `cloudflared` só entra após o `plan` registrar a licença com fonte.

## Delta Requirements

**Skip**: feature puramente nova (serviço, tabelas, rotas e perfil de compose novos; nenhum comportamento ativo é alterado e o corpus `docs/specs/current/` não existe) — feature-00c, 2026-12-08
