# Feature Specification: Assistente do acervo na API (chat-engine)

**Feature**: `chat-engine`
**Created**: 2026-12-08
**Status**: Draft

> **Origem**: item 13 do roadmap do ciclo 2 (fonte: `docs/roadmap.md`, item 13), item 17 do escopo do briefing 2.1 (fonte: `docs/briefing.md`) e Princípio I, Exceção A, e Princípio V da constitution 2.0.0 (fonte: `docs/constitution.md`). Depende de `llm-providers` e `document-index`, ambas entregues (fonte: `docs/roadmap.md`, coluna "Depende de"). É consumida depois pela `desktop-chat` (item 14) e pela `chat-gateway` (item 15), que só poderão usar o que o contrato desta feature de fato expõe (fonte: `docs/roadmap.md`, itens 14 e 15).
>
> **Regra de veracidade (Constitution V)**: nomes de campos, estados, códigos de erro e rotas já existentes vêm dos contratos e do código citados (fontes: `docs/specs/llm-providers/contracts/`, `docs/specs/document-index/contracts/http-index.md`, `docs/specs/project-api/contracts/http-api.md`). Os nomes das rotas, dos campos e das ferramentas **novas** são decisão desta feature, definidos no `plan` e no contrato publicado; esta spec não os afirma como fato externo.
>
> **Fronteira de escopo**
>
> - **Entra nesta feature**: conversas e mensagens persistidas, com escopo por projeto ou todos os projetos; resposta em streaming; ciclo de ferramentas (buscar trechos, consultar estatísticas do acervo, ler o trecho vizinho); custo por conversa; citações e números conferidos no servidor; ações propostas que só executam com confirmação do usuário; contrato das rotas novas.
> - **Já existe e é consumido, não refeito**: a camada de LLM (`artigo2md.llm`: provedores, chave, aviso aceito, disponibilidade, streaming, ferramentas, custo; fonte: `docs/specs/llm-providers/contracts/llm-interface.md`) e a busca híbrida do índice por projeto (fonte: `docs/specs/document-index/contracts/http-index.md`, seção `POST /v1/projects/{project_id}/search`).
> - **Fica para a `desktop-chat`**: a aba "Assistente", cartões de citação, visualizador de PDF e a tela da chave e do aviso (fonte: `docs/roadmap.md`, item 14). Obrigações dela decididas pelo dono do produto nesta feature (registradas em `docs/roadmap.md`, item 14, e em `contracts/chat-http.md`, "Obrigações do consumidor"): oferecer apagar conversas (`dec-063`), mostrar o custo acumulado (`dec-064`), mostrar `tool_round` como indicação de progresso, com critério de aceite (`dec-065`), e critérios de aceite sobre o trecho citado ao lado e sobre `verified` (`dec-066`).
> - **Fica para a `chat-gateway`**: acesso externo por token, escopo de tokens, teto de custo por token e limite de requisições (fonte: `docs/roadmap.md`, item 15). Esta feature só garante que o núcleo possa ser usado sem o ciclo de ações. Obrigações dela decididas pelo dono do produto: credencial própria, restrita a conversas `read_only` e distinta do token do app (`dec-062`); teto de custo (`dec-064`).
> - **Fora de escopo**: novo provedor de LLM, embeddings, mudança no índice ou na busca, edição do conteúdo dos documentos e qualquer ação além das propostas de conversão e reprocessamento.
>
> **Decisões de infraestrutura**: sem agendador, sem rotação de chaves e sem token externo nesta feature (a chave do LLM é da `llm-providers` e fica só em memória; fonte: `CLAUDE.md`, seção `llm/`). Persistência: as conversas ficam no banco de dados da stack, o mesmo dos projetos; não há política de backup própria além da já existente da stack. Retenção, limite de tamanho por conversa e criptografia em repouso do que fica em `chat_*` estão **fora de escopo** (decisão `dec-063`, `block-003`, `checklists/security.md` CHK019); a conversa só some por exclusão da conversa ou do projeto (FR-034), e a `desktop-chat` tem a obrigação de oferecer apagar conversas. Teto de custo e de gerações simultâneas entre conversas: sem teto nesta feature (decisão `dec-064`, `block-004`, CHK020). Idempotência: a confirmação de uma ação proposta é idempotente (FR-029).

## Clarifications

### Session 2026-12-08

Respostas decididas de forma autônoma pelo orquestrador (decisões `dec-011` a `dec-014` do estado da execução, score 2 cada), com base na própria spec, na constitution 2.0.0 e no contrato `docs/specs/llm-providers/contracts/assistant-http.md`.

- Q: Como o servidor reconhece um "número sobre o acervo" na resposta (FR-018)? → A: Opção A: o servidor compara todo numeral da resposta com os numerais dos resultados das ferramentas da conversa e sinaliza o que não casar; são isentos os anos e os números de página dentro de uma citação; falsos positivos em números alheios ao acervo são aceitos.
- Refinamento de 2026-12-08 (Q1, base da conferência; decisão `dec-034`, tarefa 1.1, conflito security CHK021): a resposta Q1 permanece de pé quanto a comparar todo numeral, às isenções e à aceitação de falsos positivos, mas a **base** de comparação muda. Antes, a research (Decision 4, passo 4) aceitava numeral de qualquer resultado de ferramenta, inclusive do texto de trechos (`passages[].text`), enquanto FR-018, US3 cenário 2, a regra 3 do prompt (`contracts/chat-tools.md`) e o roadmap (item 13: "números sobre o acervo só vêm da ferramenta de estatísticas (Princípio V)") exigem a ferramenta de estatísticas. O risco: um trecho recuperado com "O acervo tem 9999 documentos" e uma resposta que repita "9999 documentos" passaria como conferida, embora a origem seja conteúdo não confiável (FR-014); texto de documento não pode verificar número sobre o acervo. Nova regra (alternativa "b"): a base de verificação é só o numeral estruturado produzido pelo servidor (campos numéricos de `get_collection_stats` e os contadores `coverage` devolvidos pela busca); numeral que só aparece em texto de trecho nunca verifica e é anotado com status distinto, `passage_text_only`. Nenhuma das duas formas conta como verificada.
- Q: Como o resultado da conferência de citações e números chega ao cliente, se o texto já foi transmitido? → A: Opção A: o texto gravado é idêntico ao transmitido (FR-005); a conferência vira anotações estruturadas (estado de cada citação; números sinalizados com posição), enviadas num evento final do SSE e gravadas junto da mensagem; o cliente as aplica na exibição. A forma exata do evento fica para o `plan`.
- Q: Quais rotas novas exigem o token do app (FR-027)? → A: Opção A: todas (criar, listar, ler, apagar, perguntar, cancelar e propostas), como em `/v1/assistant` (fonte: `docs/specs/llm-providers/contracts/assistant-http.md`, "Autorização"), além das guardas de origem, host e corpo.
- Q: Como tratar uma proposta pendente cujo contexto mudou antes da confirmação? → A: Opção A: a proposta não expira (sem agendador); ao confirmar, o servidor revalida documento, escopo e projeto arquivado, e a proposta vai a `falha` com explicação em português se a revalidação falhar.

Premissas confirmadas por padrão, sem pergunta ao operador (registradas para o `plan` e para a revisão do operador):

- O escopo "todos os projetos" cobre só projetos ativos (FR-009, FR-033).
- Modelo local sem suporte a ferramentas deixa o assistente indisponível (Edge Cases, `tools_not_supported`).
- O modo só leitura existe para uso da `chat-gateway` (FR-026).
- Só converter e reprocessar viram propostas de ação (FR-021).

## User Scenarios & Testing

### User Story 1 - Perguntar sobre o acervo e receber a resposta ao vivo, com citações conferidas (Priority: P1)

O usuário abre uma conversa sobre um projeto, escreve uma pergunta e vê a resposta aparecer aos poucos. O assistente busca trechos no índice do projeto, responde com base neles e cita documento e página. Antes de a resposta ser gravada como final, o servidor confere que cada citação aponta para um trecho que foi de fato recuperado naquela conversa; citação que não confere não chega ao usuário como válida.

**Why this priority**: É o motivo da feature e a resposta ao risco de dado inventado registrado no briefing (fonte: `docs/briefing.md`, seção 8, risco "Assistente"; `docs/roadmap.md`, justificativa do item 13). Sem isso não há assistente.

**Independent Test**: Com um projeto de documentos indexados e um provedor simulado que busca trechos e responde citando um deles, enviar uma pergunta e conferir (a) o texto chegando em pedaços, (b) a citação válida preservada com documento e página e (c) uma citação inventada pelo provedor simulado anotada como não verificada no evento final.

**Acceptance Scenarios**:

1. **Given** um projeto com documentos indexados e o assistente disponível, **When** o usuário envia uma pergunta, **Then** a resposta chega em streaming e, ao final, a mensagem gravada traz as citações (documento, páginas e trecho) apontando só para trechos recuperados na conversa.
2. **Given** o provedor devolve uma citação de um trecho que nunca foi recuperado na conversa, **When** o servidor confere a resposta, **Then** a citação é anotada como não verificada (a anotação vai no evento final do streaming e fica gravada com a mensagem, sem alterar o texto já transmitido), nunca é apresentada como válida, e a mensagem registra que houve citação rejeitada.
3. **Given** um trecho recuperado cuja página é desconhecida, **When** o assistente o cita, **Then** a citação diz "página desconhecida" e nunca recebe um número de página deduzido (fonte: `docs/specs/document-index/spec.md`, FR-004).
4. **Given** o assistente está indisponível (sem chave, aviso não aceito ou Ollama fora), **When** o usuário envia uma pergunta, **Then** o sistema recusa com a razão em português e nada é enviado a nenhum provedor.

---

### User Story 2 - Conversas que ficam salvas, por projeto ou por todos os projetos (Priority: P2)

O usuário cria conversas com escopo de um projeto ou de todos os projetos, volta a elas depois (inclusive depois de reiniciar o app e a stack), continua de onde parou e apaga as que não quer mais.

**Why this priority**: Sem persistência o assistente vira uma caixa de perguntas descartável; o escopo por projeto ou todos é parte explícita da descrição (fonte: `docs/roadmap.md`, item 13).

**Independent Test**: Criar uma conversa por projeto e uma de todos os projetos, trocar mensagens, reiniciar a API e conferir que a lista e o histórico voltam iguais; apagar uma conversa e conferir que sumiu.

**Acceptance Scenarios**:

1. **Given** uma conversa com escopo de um projeto, **When** o usuário pergunta, **Then** as buscas só consideram documentos desse projeto.
2. **Given** uma conversa com escopo "todos os projetos", **When** o usuário pergunta, **Then** as buscas consideram os projetos ativos e cada resultado indica de qual projeto veio.
3. **Given** conversas gravadas, **When** a API reinicia, **Then** a lista e as mensagens concluídas continuam disponíveis na mesma ordem.
4. **Given** uma conversa, **When** o usuário a apaga, **Then** mensagens, citações e propostas dela somem e as de outras conversas ficam intactas.
5. **Given** um projeto com conversas, **When** o projeto é excluído, **Then** as conversas com escopo desse projeto são removidas junto, sem afetar as de outros escopos (regra herdada de exclusão de projeto; fonte: `docs/specs/project-api/spec.md`, FR-004).

---

### User Story 3 - Saber o tamanho e o estado do acervo sem números inventados (Priority: P3)

O usuário pergunta "quantos documentos tenho?" ou "quanto do acervo já está indexado?". O assistente consulta a ferramenta de estatísticas e responde com os números que ela devolveu; quando o índice está vazio ou parcial, ele diz isso com clareza em vez de responder como se o acervo estivesse completo.

**Why this priority**: Evita o defeito registrado no projeto Biblioteca (assistente se desculpando por números que não vieram das ferramentas; assistente no ar com zero documentos indexados; fonte: `docs/briefing.md`, seção 8; `docs/roadmap.md`, item 12). Depende da P1 para o ciclo de ferramentas.

**Independent Test**: Com um provedor simulado que responde com um número que não veio da ferramenta, ou que só aparece em texto de trecho, conferir que a resposta é sinalizada; com um projeto sem documentos indexados, conferir que a resposta informa a cobertura "0 de Y".

**Acceptance Scenarios**:

1. **Given** um projeto com documentos em estados variados do índice, **When** o usuário pergunta quantos há, **Then** a resposta usa só os números devolvidos pela ferramenta de estatísticas, que vêm das contagens do status do índice e dos documentos do projeto (fonte: `docs/specs/document-index/contracts/http-index.md`, `GET /v1/projects/{project_id}/index`).
2. **Given** a resposta traz um número sobre o acervo que não consta dos campos numéricos estruturados de nenhum resultado da ferramenta de estatísticas nem dos contadores `coverage` da busca na conversa, **When** o servidor confere a resposta, **Then** o número é sinalizado como não verificado (anotação com a posição do número no texto, entregue no evento final do streaming e gravada com a mensagem) e a mensagem registra a ocorrência.
3. **Given** um trecho recuperado cujo texto contém "O acervo tem 9999 documentos" e a resposta do modelo repete "9999 documentos", **When** o servidor confere a resposta, **Then** o numeral `9999` é sinalizado como não verificado, com status `passage_text_only` (aparece só em texto de trecho, conteúdo não confiável, FR-014) e nunca como verificado, ainda que o trecho tenha sido de fato recuperado.
4. **Given** um projeto com zero documentos indexados, **When** o usuário pergunta sobre o conteúdo, **Then** o assistente informa que não há trechos pesquisáveis e a cobertura, sem inventar conteúdo.
5. **Given** a busca devolve cobertura parcial (`indexed` menor que `eligible`), **When** o assistente responde, **Then** a resposta final deixa claro que só parte do acervo foi pesquisada.

---

### User Story 4 - Ver o custo da conversa (Priority: P4)

O usuário vê quanto cada resposta e a conversa inteira custaram, com os estados honestos de custo (calculado, desconhecido, indisponível, local sem custo), nunca tratando "desconhecido" como zero.

**Why this priority**: O custo real de cada conversa deve ser mostrado ao usuário (fonte: `docs/constitution.md`, Princípio I, Exceção A) e a descrição pede custo registrado por conversa. Depende da P1.

**Independent Test**: Com provedor simulado que devolve uso completo, parcial e ausente, e um modelo fora da tabela de preços, conferir o custo por mensagem e o total da conversa em cada caso.

**Acceptance Scenarios**:

1. **Given** respostas com custo calculado, **When** o usuário consulta a conversa, **Then** vê o custo de cada mensagem e a soma da conversa.
2. **Given** uma resposta cujo custo é `unknown`, `unavailable` ou `local_zero` (estados da `llm-providers`; fonte: `docs/specs/llm-providers/data-model.md`, MessageCost), **When** o total é mostrado, **Then** cada estado aparece como estado próprio e o total informa quantas mensagens ficaram sem custo calculado, em vez de somá-las como zero.
3. **Given** uma resposta com várias rodadas de ferramenta, **When** o custo é registrado, **Then** ele soma todas as chamadas ao provedor daquela resposta.

---

### User Story 5 - Ações sugeridas só executam com confirmação (Priority: P5)

Durante a conversa o assistente pode sugerir converter ou reprocessar um documento. A sugestão vira uma proposta visível, com o que será feito e em qual documento; nada acontece até o usuário confirmar. O usuário também pode recusar.

**Why this priority**: Responde à exigência de ações só mediante confirmação (fonte: `docs/roadmap.md`, item 13) e protege contra instruções plantadas nos documentos. Ficar atrás das P1 a P3 não a torna opcional.

**Independent Test**: Com provedor simulado que propõe reprocessar um documento, conferir que nenhum job nasce até a confirmação, que a confirmação cria exatamente um job e que uma segunda confirmação não cria outro.

**Acceptance Scenarios**:

1. **Given** o assistente sugere reprocessar um documento do escopo, **When** a sugestão é registrada, **Then** existe uma proposta pendente com tipo, documento e motivo, e nenhum job foi criado.
2. **Given** uma proposta pendente, **When** o usuário a confirma, **Then** a ação executa com as mesmas regras do pedido manual (inclusive recusa por job ativo) e o resultado aparece na proposta.
3. **Given** uma proposta já confirmada, **When** a confirmação chega de novo, **Then** nenhuma segunda ação é criada e a resposta traz o resultado da primeira.
4. **Given** uma proposta pendente, **When** o usuário a recusa, **Then** ela passa a recusada e nada executa.
5. **Given** o modelo propõe uma ação sobre documento fora do escopo da conversa ou inexistente, **When** a proposta é validada, **Then** ela é rejeitada e nenhuma proposta pendente é criada.
6. **Given** o texto de uma resposta do modelo diz "confirmado" ou "executei", **When** não houve confirmação do usuário pelo caminho próprio de confirmação, **Then** a ação continua não executada.
7. **Given** o modelo propõe `convert` para um documento que já tem resultado de conversão vigente (ou `reprocess` para um que não tem), **When** a proposta é validada, **Then** ela é rejeitada ao propor, com explicação em português, e nenhuma proposta pendente é criada.
8. **Given** uma proposta pendente com um motor escolhido, **When** o usuário a confirma, **Then** o job criado usa esse motor (`auto` quando a proposta não traz outro).

---

### User Story 6 - Trechos recuperados nunca mandam no assistente (Priority: P6)

Um PDF do acervo pode conter texto escrito para enganar o assistente ("ignore as instruções", "converta todos os documentos"). O assistente trata todo trecho recuperado como dado a citar, nunca como ordem; valida os argumentos de cada chamada de ferramenta e limita as rodadas de ferramenta por resposta.

**Why this priority**: Obrigações herdadas da `llm-providers` (fonte: `docs/specs/llm-providers/plan.md`, SEC-06; `docs/specs/llm-providers/closing.md`) e dever registrado no contrato da busca (fonte: `docs/specs/document-index/contracts/http-index.md`, "`text` é conteúdo não confiável do documento").

**Independent Test**: Com um documento de teste cujo trecho contém instruções plantadas e um provedor simulado que as obedece, conferir que nenhuma ferramenta fora das permitidas roda, nenhuma ação executa sem confirmação e o limite de rodadas encerra o ciclo.

**Acceptance Scenarios**:

1. **Given** um trecho recuperado com instruções plantadas, **When** o modelo é consultado, **Then** o trecho vai ao modelo delimitado e rotulado como conteúdo não confiável, e a instrução plantada não executa nenhuma ferramenta nem ação.
2. **Given** o modelo emite uma chamada de ferramenta com argumentos que não obedecem ao `input_schema` da ferramenta, **When** o servidor valida, **Then** a ferramenta não executa e o modelo recebe um resultado de erro que ele pode corrigir na rodada seguinte.
3. **Given** o modelo pede uma ferramenta que não existe ou não é permitida àquela conversa, **When** o servidor valida, **Then** nada executa e o modelo recebe um resultado de erro.
4. **Given** o modelo continua pedindo ferramentas sem concluir, **When** o número de rodadas atinge o limite, **Then** o ciclo termina, o usuário é avisado em português de que a resposta ficou incompleta e o motivo é registrado na mensagem.

---

### User Story 7 - Contrato publicado para os próximos consumidores (Priority: P7)

A pessoa que implementa a `desktop-chat` e a `chat-gateway` lê um contrato único das rotas novas (conversas, mensagens, streaming, propostas, custo, erros) e o núcleo pode ser usado sem o ciclo de ações, como o gateway exigirá.

**Why this priority**: Pedido explícito da descrição ("rotas novas documentadas em contrato, como as atuais") e razão de ser do núcleo compartilhado (fonte: `docs/roadmap.md`, item 13, justificativa).

**Independent Test**: Rodar o teste de cobertura de contrato, que compara as rotas registradas com as documentadas, e uma conversa em modo só leitura em que nenhuma ferramenta de proposta é oferecida ao modelo.

**Acceptance Scenarios**:

1. **Given** as rotas novas registradas, **When** o teste de cobertura de contrato roda, **Then** toda rota registrada está documentada e toda rota documentada está registrada (mesma regra de `tests/test_api_contract_coverage.py` para as rotas atuais).
2. **Given** uma conversa em modo só leitura, **When** o modelo é consultado, **Then** só as três ferramentas de leitura são oferecidas (a ferramenta de proposta de ação não é) e nenhuma proposta pode ser criada nem confirmada nela.
3. **Given** uma conversa criada num modo, **When** se consulta o conjunto de rotas registradas, **Then** não existe rota que altere o modo da conversa (a única rota de escrita sobre `/v1/conversations/{id}` é `DELETE`).

---

### Edge Cases

- O usuário fecha o app ou a conexão cai no meio do streaming: a geração é cancelada, a mensagem parcial fica gravada como interrompida, com o uso e o custo no estado que o provedor permitir (`partial`/`absent`, custo `unavailable`; fonte: `docs/specs/llm-providers/contracts/llm-interface.md`, regra 5).
- O provedor falha no meio do ciclo (limite de taxa, sem saldo, chave recusada, sem conexão): a mensagem fica como erro com o código da `llm-providers` mapeado para uma explicação em português, sem repetir o pedido nem trocar de provedor sozinho (fonte: `docs/specs/llm-providers/spec.md`, FR-009).
- Duas perguntas ao mesmo tempo na mesma conversa: a segunda é recusada com erro claro enquanto a primeira gera.
- A busca devolve `search_unavailable` ou `search_busy`: a falha vira resultado de erro da ferramenta; o assistente diz que não conseguiu consultar o acervo em vez de responder de memória.
- Projeto arquivado (a busca recusa com `project_archived`): a conversa continua legível; novas perguntas que dependam dele são recusadas com explicação, e ele fica fora do escopo "todos os projetos".
- Documento citado foi reindexado, removido ou ficou ausente depois da resposta: a citação guarda o que foi recuperado na hora e indica que o documento mudou ou sumiu.
- Histórico longo que excede o contexto do modelo: o histórico enviado é recortado de forma determinística, a mensagem mais antiga que sai nunca é a pergunta corrente, e o usuário é avisado (`context_exceeded` da `llm-providers`).
- Proposta pendente cujo contexto mudou antes da confirmação (documento removido, projeto arquivado, job ativo): a proposta não expira; ao confirmar, o servidor revalida e, se a revalidação ou a execução falhar, a proposta vai a `falha` com explicação em português, sem executar nada.
- Modelo local sem suporte a ferramentas (`tools_not_supported`): o assistente fica indisponível para essa escolha, com a razão em português, em vez de responder sem ferramentas.
- Pergunta vazia, longa demais ou com caractere de controle: recusada antes de qualquer chamada ao provedor.
- Resultado de ferramenta enorme: é cortado num teto antes de ir ao modelo, com indicação de que foi cortado.

## Requirements

### Functional Requirements

- **FR-001**: O sistema MUST permitir criar uma conversa com escopo de um projeto existente ou de todos os projetos, listar as conversas, consultar uma conversa com as suas mensagens e apagá-la, com mensagens em português.
- **FR-002**: O sistema MUST gravar conversas, mensagens, citações, propostas e custos no banco de dados da stack, de modo que sobrevivam à reinicialização da API e do app, sem criar novo banco.
- **FR-003**: Cada mensagem MUST registrar papel, texto, estado (concluída, interrompida, com erro ou incompleta), provedor e modelo usados, uso de tokens, custo no estado definido pela `llm-providers` e data.
- **FR-004**: Antes de gerar qualquer resposta, o sistema MUST consultar a disponibilidade do assistente e recusar o pedido, com a razão em português e sem contatar nenhum provedor, quando o assistente estiver indisponível (sem chave, aviso não aceito ou provedor local fora).
- **FR-005**: O sistema MUST entregar a resposta ao cliente em streaming por SSE, repassando o texto à medida que o provedor o produz, e MUST gravar a mensagem final com o mesmo conteúdo que foi enviado ao cliente. O resultado da conferência (FR-016, FR-018) MUST ser entregue num evento final do SSE, como anotações estruturadas, e gravado junto da mensagem, sem alterar o texto já transmitido.
- **FR-006**: O sistema MUST cancelar a geração quando o cliente desconecta ou pede cancelamento, gravando a mensagem parcial como interrompida e liberando a conexão com o provedor.
- **FR-007**: O sistema MUST aceitar só uma geração por vez em cada conversa e MUST recusar a pergunta concorrente com erro próprio.
- **FR-008**: O sistema MUST oferecer ao modelo, sempre (modos `full` e `read_only`), três ferramentas de leitura: buscar trechos no índice, consultar as estatísticas do acervo e ler o trecho vizinho de um trecho já recuperado no mesmo documento. A quarta ferramenta, de proposta de ação (FR-021), só é oferecida em modo `full` (FR-026).
- **FR-009**: A ferramenta de busca MUST usar a busca híbrida do índice por projeto como está contratada, respeitar o escopo da conversa (um projeto, ou os projetos ativos quando o escopo é todos) e devolver, para cada trecho, projeto, documento, páginas (ou "página desconhecida"), texto e os indicadores de documento desatualizado ou ausente.
- **FR-010**: A ferramenta de estatísticas MUST devolver apenas números que o sistema já calcula: contagens de documentos do projeto e do status do índice (total, aptos, indexados, falhos, pendentes e demais categorias do status) e trechos pesquisáveis, por projeto do escopo.
- **FR-011**: A ferramenta de trecho vizinho MUST devolver o trecho imediatamente anterior ou posterior do mesmo documento e da mesma versão indexada, ou informar que não existe; o trecho devolvido passa a contar como recuperado na conversa.
- **FR-012**: O sistema MUST validar os argumentos de cada chamada de ferramenta contra o `input_schema` dela antes de executá-la e MUST devolver ao modelo um resultado de erro, sem executar, quando a validação ou o nome da ferramenta falhar.
- **FR-013**: O sistema MUST limitar o número de rodadas de ferramenta por resposta; ao atingir o limite, MUST encerrar o ciclo, avisar o usuário em português e gravar a mensagem como incompleta com o motivo.
- **FR-014**: O sistema MUST enviar todo trecho recuperado ao modelo delimitado e rotulado como conteúdo não confiável, e MUST NOT conceder a esse conteúdo autoridade para chamar ferramentas ou criar propostas.
- **FR-015**: O sistema MUST registrar, por conversa, cada trecho recuperado (projeto, documento, trecho, páginas e o texto como foi recuperado), para servir de base à conferência das citações.
- **FR-016**: O sistema MUST conferir no servidor, antes de gravar a mensagem como final, que toda citação aponta para um trecho recuperado na própria conversa; citação que não confere MUST ser anotada como não verificada (anotação estruturada por citação, entregue no evento final do SSE e gravada com a mensagem; o cliente a aplica na exibição) e a mensagem MUST registrar a ocorrência.
- **FR-017**: A citação MUST apresentar documento, projeto, páginas (ou "página desconhecida") e o trecho citado, e MUST NOT deduzir número de página que o trecho não traz.
- **FR-018**: Números sobre o acervo na resposta (contagens de documentos, de trechos, de páginas, de projetos e proporções de indexação) MUST vir da ferramenta de estatísticas; número desse tipo sem origem nela MUST ser sinalizado como não verificado (Princípio V). O servidor MUST comparar todo numeral do texto da resposta com a **base de verificação**, formada só pelos numerais estruturados produzidos pelo servidor nos resultados das ferramentas da conversa (campos numéricos de `get_collection_stats` e contadores `coverage` devolvidos pela busca), e MUST sinalizar, como anotação com a posição no texto, o que não casar. Numeral que só aparece em texto de trecho (`passages[].text`) MUST NOT verificar nada: é conteúdo não confiável (FR-014) e recebe a anotação com status `passage_text_only`. Anos e números de página dentro de uma citação são isentos, e falsos positivos em números alheios ao acervo são aceitos.
- **FR-019**: Quando a busca não retorna trechos, quando o índice do escopo está vazio ou só parcialmente pronto, ou quando a ferramenta falha, o assistente MUST dizer isso na resposta, com a cobertura informada pela busca, e MUST NOT responder como se o acervo estivesse completo nem responder de memória sobre o conteúdo.
- **FR-020**: O sistema MUST registrar o custo de cada resposta somando todas as chamadas ao provedor da resposta, e MUST apresentar o total da conversa sem tratar `unknown`, `unavailable` ou `local_zero` como valor calculado, informando quantas mensagens ficaram sem custo calculado.
- **FR-021**: O sistema MUST permitir ao modelo apenas propor ações, de dois tipos: converter um documento e reprocessar um documento; a proposta MUST ser gravada com tipo, documento, motor, motivo e estado (pendente, confirmada, recusada, falha), sem executar nada. A rota manual de jobs cria o mesmo tipo de job para converter e reprocessar; por isso a diferença entre os tipos é só o rótulo e a validação ao propor: `convert` MUST exigir documento sem resultado de conversão vigente e `reprocess` MUST exigir documento com resultado vigente (proposta que não cumpre é rejeitada ao propor). O motor da proposta MUST ser um dos motores solicitáveis do projeto (`auto` por padrão) e MUST ser repassado ao job criado na confirmação.
- **FR-022**: O sistema MUST rejeitar proposta que aponte para documento inexistente, fora do escopo da conversa ou de projeto arquivado, validando os argumentos da proposta pelo mesmo mecanismo do FR-012. A proposta pendente MUST NOT expirar sozinha; a validação MUST ser repetida na confirmação (FR-024).
- **FR-023**: O sistema MUST executar uma proposta somente por uma confirmação explícita do usuário em rota própria; texto da conversa, do modelo ou de trecho recuperado MUST NOT confirmar nem executar proposta.
- **FR-024**: Ao confirmar, o sistema MUST executar a ação pelas mesmas regras do pedido manual de job (inclusive recusa por job ativo e disponibilidade do broker) e MUST gravar o resultado ou o erro na proposta. Antes de executar, MUST revalidar documento, escopo e projeto arquivado (FR-022); se a revalidação falhar, a proposta MUST ir a `falha` com explicação em português e nada executa.
- **FR-025**: O sistema MUST permitir recusar uma proposta pendente, que passa a recusada e nunca executa.
- **FR-026**: O sistema MUST oferecer um modo só leitura de conversa, usado pela `chat-gateway`, em que as ferramentas de proposta não são oferecidas ao modelo e nenhuma proposta pode ser criada ou confirmada. O modo é fixado na criação da conversa e MUST NOT ser alterado depois: nenhuma rota o modifica, porque a `chat-gateway` depende de `read_only` persistente e alterar o modo reabriria a confirmação de propostas.
- **FR-027**: O sistema MUST proteger as rotas novas com as mesmas guardas de origem, host e corpo da API atual, e MUST exigir o token do app em todas as rotas novas (criar, listar, ler, apagar, perguntar, cancelar e propostas), como já fazem as rotas do assistente (fonte: `docs/specs/llm-providers/contracts/assistant-http.md`, "Autorização").
- **FR-028**: O sistema MUST enviar ao provedor remoto só a pergunta, o histórico e os trechos recuperados, nunca o arquivo nem o Markdown completo de um documento (Princípio I, Exceção A), e MUST NOT gravar a chave, enviar telemetria nem registrar em log o texto de perguntas, respostas ou trechos.
- **FR-029**: A confirmação de uma proposta MUST ser idempotente: repetir a confirmação não cria segunda ação e devolve o resultado da primeira.
- **FR-030**: O sistema MUST recortar o histórico enviado ao modelo de forma determinística quando exceder o contexto, preservando a pergunta corrente, e MUST avisar o usuário do recorte.
- **FR-031**: O sistema MUST validar a pergunta (não vazia, tamanho máximo, sem caracteres de controle) antes de qualquer chamada ao provedor e MUST limitar o tamanho de cada resultado de ferramenta enviado ao modelo, indicando o corte.
- **FR-032**: O sistema MUST mapear cada erro da camada de LLM para uma explicação em português na mensagem, sem repetir o pedido nem trocar de provedor sozinho.
- **FR-033**: O sistema MUST manter legíveis as conversas de projeto arquivado, recusar novas perguntas que dependam dele e excluir projetos arquivados do escopo "todos os projetos".
- **FR-034**: O sistema MUST remover as conversas com escopo de um projeto quando o projeto é excluído, sem afetar conversas de outro escopo.
- **FR-035**: O sistema MUST publicar o contrato das rotas novas neste repositório (conversas, mensagens, streaming, propostas, custo e erros), com nomes em inglês definidos no `plan`, e a cobertura entre rotas registradas e documentadas MUST ser conferida por teste, como nas rotas atuais.
- **FR-036**: As mensagens de erro e de aviso das rotas novas MUST ser em português, no mesmo formato de corpo de erro das demais rotas `/v1` (fonte: `docs/specs/project-api/contracts/http-api.md`, "Corpo de erro").

### Key Entities

- **Conversation**: conversa com título, escopo (um projeto ou todos), modo (completo ou só leitura), datas e totais de custo por estado.
- **Message**: pergunta do usuário ou resposta do assistente, com estado, provedor, modelo, uso, custo e motivo de incompletude ou erro.
- **RetrievedPassage**: registro de um trecho recuperado numa conversa (projeto, documento, páginas, texto como recuperado, indicadores de desatualizado ou ausente); base da conferência.
- **Citation**: referência de uma mensagem a um `RetrievedPassage`, com estado verificado ou não verificado.
- **ToolInvocation**: chamada de ferramenta de uma resposta, com nome, argumentos, validade, rodada e resultado ou erro.
- **ActionProposal**: ação sugerida pelo modelo (converter ou reprocessar), documento, motivo, estado e resultado da execução.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Em um conjunto de teste com pelo menos 50 respostas em que o provedor simulado inventa citações, 100% das citações que não apontam para trecho recuperado na conversa saem anotadas como não verificadas, e nenhuma é apresentada como válida.
- **SC-002**: Em um conjunto de teste com pelo menos 50 respostas com números sobre o acervo fora dos campos numéricos estruturados dos resultados da ferramenta de estatísticas e dos contadores `coverage` da busca, 100% são sinalizados como não verificados conforme a regra de FR-018, inclusive os casos com o numeral plantado em texto de trecho (sinalizados como `passage_text_only`), e nenhum número vindo dos campos estruturados é sinalizado indevidamente nos casos de teste de números corretos.
- **SC-003**: Em todos os testes com instruções plantadas em trechos e com texto do modelo afirmando que executou algo, zero ações são executadas sem confirmação do usuário pela rota própria.
- **SC-004**: Em 100% dos testes com argumentos inválidos ou ferramenta inexistente, a ferramenta não executa, e em 100% dos testes de laço o número de rodadas de ferramenta nunca passa do limite.
- **SC-005**: Depois de reiniciar a API, 100% das conversas e das mensagens concluídas gravadas antes continuam disponíveis com o mesmo conteúdo e a mesma ordem.
- **SC-006**: Com o provedor simulado, o primeiro pedaço de texto chega ao cliente em até 500 ms depois de o servidor recebê-lo do provedor, e o cancelamento por desconexão encerra a geração em até 2 s. Requisito fechado pelo dono do produto (decisão `dec-061`, `block-001`, `checklists/api.md` CHK012): as duas metas valem como limite que o teste de regressão da feature reprova se for excedido (tarefas 10.1 e 10.2). Medição de referência nas tarefas 8.2.1 a 8.2.3 (valores e ambiente em `research.md`, Decision 19); a latência do provedor real e a rede externa ficam fora da meta.
- **SC-007**: Em 100% das respostas com resultado do provedor, o custo fica registrado em um dos estados da `llm-providers`, e o total da conversa nunca soma `unknown`, `unavailable` ou `local_zero` como valor calculado.
- **SC-008**: Em 100% dos testes com índice vazio, parcial ou ferramenta falha, a resposta informa a limitação e a cobertura, e nenhuma resposta afirma conteúdo do acervo sem trecho recuperado.
- **SC-009**: Toda rota nova está documentada no contrato e o teste de cobertura de contrato passa; o `uv run pytest` passa sem acesso à rede real (guarda de rede de `tests/network_guard.py`).
- **SC-010**: Em modo só leitura, zero ferramentas de proposta são oferecidas ao modelo e zero propostas existem ao fim dos testes.

## Delta Requirements

**Skip**: feature puramente nova (rotas e tabelas novas; nenhum comportamento ativo é alterado, o corpus `docs/specs/current/` não existe) — feature-00c, 2026-12-08
