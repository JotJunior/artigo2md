# API Checklist: Assistente do acervo na API (chat-engine)

**Purpose**: validar a qualidade dos requisitos das rotas, do streaming SSE, dos erros e das ferramentas do assistente (spec, plan e contratos `chat-http.md` e `chat-tools.md`). Valida os requisitos escritos, não a implementação.
**Created**: 2026-12-08
**Feature**: [spec.md](../spec.md)

## Contrato de rotas e erros

- [x] CHK001 - Toda rota nova tem método, caminho, corpo, querystring, códigos de sucesso e códigos de erro definidos? [Completude, Spec §FR-035; contracts/chat-http.md, seções `POST/GET/DELETE /v1/conversations...`] {auto}
- [x] CHK002 - Os códigos de erro novos têm status, mensagem em português e condição de disparo, e os reutilizados estão listados? [Completude, Spec §FR-036; contracts/chat-http.md, "Códigos de erro novos"] {auto}
- [x] CHK003 - A ordem de validação da pergunta antes de qualquer chamada ao provedor é explícita (formato, conteúdo, existência, concorrência, arquivado, índice de teste, disponibilidade)? [Clareza, Spec §FR-004, §FR-031; contracts/chat-http.md, `POST .../messages`, itens 1 a 7] {auto}
- [x] CHK004 - Os limites de tamanho da pergunta e do título estão quantificados (1 a 4000 e 1 a 200 caracteres, sem controle além de tabulação e quebra de linha)? [Mensurabilidade, Spec §FR-031; contracts/chat-http.md] {auto}
- [x] CHK005 - O valor padrão do título quando omitido está definido? [Completude, data-model.md, tabela `chat_conversations`, "padrão 'Nova conversa'"] {auto}
- [x] CHK006 - O formato do corpo de erro e a lista de campos `snake_case` seguem as convenções herdadas de `http-api.md`? [Consistência, Spec §FR-036; contracts/chat-http.md, parágrafo "Convenções herdadas"] {auto}
- [x] CHK007 - Paginação e ordenação de `GET /v1/conversations` e de `.../messages` estão definidas com faixas numéricas? [Clareza, contracts/chat-http.md, `limit` 1..500, `offset` >= 0, ordem por `updated_at`/`id`] {auto}
- [x] CHK008 - O modo da conversa (`full`/`read_only`) é imutável depois da criação? A spec e o contrato não dizem isso expressamente (só não existe rota de alteração). [Ambiguity, Spec §FR-026; contracts/chat-http.md, `POST /v1/conversations`] {auto} — resolvido pela decisão `dec-036` (tarefa 1.3): `mode` imutável; alterados spec.md (FR-026, US7 cenário 3), data-model.md (`chat_conversations.mode`), contracts/chat-http.md (`POST /v1/conversations`, `Conversation`) e quickstart.md (cenário 10)

## Streaming (SSE)

- [x] CHK009 - Os tipos de evento SSE, o payload de cada um e a garantia de "exatamente um `message_final`, por último" estão definidos? [Completude, Spec §FR-005; contracts/chat-http.md, tabela de eventos] {auto}
- [x] CHK010 - O comportamento em falha depois de aberto o fluxo (erro do provedor, limite de rodadas, cancelamento, desconexão) está definido sem status HTTP de erro? [Cobertura, Spec §FR-006, §FR-013; contracts/chat-http.md; research.md, Decision 16] {auto}
- [x] CHK011 - A relação entre texto transmitido, texto gravado e anotações finais é inequívoca (o texto não é reescrito; a conferência vai só em `message_final`)? [Consistência, Spec §FR-005, §FR-016; contracts/chat-http.md, "O texto final gravado é a concatenação dos `text_delta`"] {auto}
- [x] CHK012 - As metas de latência do primeiro pedaço (500 ms) e do cancelamento (2 s) são requisitos fechados? Estão marcadas como "propostas, a confirmar", e o método de medição só está na research. [Assumption, Spec §SC-006; research.md, Decision 19] {humano} — resolvido pela decisão `dec-061` (`block-001`, tarefa 9.2; opção recomendada aceita pelo dono do produto): as metas viram requisito fechado em SC-006, com teste de regressão nas tarefas 10.1 e 10.2
- [x] CHK013 - A recuperação de uma geração órfã (queda da API no meio) tem estado final e aviso definidos? [Cobertura, research.md, Decision 15; contracts/chat-http.md, aviso `api_restarted`] {auto}

## Ferramentas e ciclo

- [x] CHK014 - O número e o conjunto de ferramentas oferecidas ao modelo são consistentes entre spec, plan e contrato? FR-008 diz "três ferramentas" e o contrato e o plan definem quatro (`propose_action` além das três). [Conflict, Spec §FR-008 vs §FR-021; contracts/chat-tools.md, tabela "Ferramentas"; plan.md, "4 ferramentas"] {auto} — resolvido pela decisão `dec-035` (tarefa 1.2): FR-008 = três ferramentas de leitura sempre oferecidas; `propose_action` é a quarta, só em `full` (FR-021, FR-026); spec.md alterada (FR-008, US7 cenário 2), plan.md e contratos já consistentes
- [x] CHK015 - Cada ferramenta tem campos, tipos, faixas e regra de escopo definidos, e o resultado de erro tem lista fechada de códigos? [Completude, Spec §FR-008 a §FR-012; contracts/chat-tools.md] {auto}
- [x] CHK016 - Os tetos do ciclo (rodadas, chamadas por rodada, caracteres por resultado, propostas por resposta, projetos por busca) estão quantificados e com fonte de configuração? [Mensurabilidade, Spec §FR-013, §FR-031; research.md, Decision 13] {auto}
- [x] CHK017 - O mapeamento de cada `finish_reason` para estado e motivo da mensagem é uma tabela completa? [Completude, Spec §FR-003; research.md, Decision 16] {auto}
- [x] CHK018 - O tratamento de falha da busca (`search_unavailable`, `search_busy`, `project_archived`) como resultado de erro da ferramenta, e não exceção, está especificado? [Cobertura, Spec §Edge Cases; contracts/chat-tools.md, `search_passages`] {auto}
- [x] CHK019 - A diferença de semântica entre `convert` e `reprocess` está definida na spec? Só o data-model a define (e marcada `[PROPOSTA]`), e o campo `engine` da proposta não aparece em FR-021. [Ambiguity, Spec §FR-021; data-model.md, "Validação ao propor"; contracts/chat-http.md, `ActionProposal.engine`] {auto} — resolvido pela decisão `dec-037` (tarefa 1.4): `convert` exige documento sem resultado, `reprocess` com resultado, `engine` de `REQUESTED_ENGINES` repassado ao job; alterados spec.md (FR-021, US5 cenários 7 e 8) e data-model.md ("Validação ao propor", sem `[PROPOSTA]`)

## Propostas e idempotência

- [x] CHK020 - A máquina de estados da proposta (pendente, confirmada, recusada, falha) e as respostas para cada combinação rota x estado estão enumeradas? [Completude, Spec §FR-021 a §FR-025, §FR-029; contracts/chat-http.md, `.../confirm` itens 1 a 5 e `.../decline`] {auto}
- [x] CHK021 - A idempotência da confirmação define o resultado da repetição (mesma proposta, mesmo `job`, nenhum job novo)? [Clareza, Spec §FR-029; contracts/chat-http.md, `.../confirm` item 4] {auto}

## Custo e persistência

- [x] CHK022 - O agregado de custo da conversa separa `computed` dos demais estados e informa contagens, sem somar `unknown`/`unavailable`/`local_zero` como valor? [Clareza, Spec §FR-020; contracts/chat-http.md, `Conversation.cost`] {auto}
- [x] CHK023 - As regras de cascata de exclusão (conversa e projeto) estão definidas nas chaves estrangeiras? [Completude, Spec §FR-034; data-model.md, `ON DELETE CASCADE`] {auto}

## Notes

- Items `{auto}` resolvidos pelo agente contra spec, plan, research, data-model e contratos; `[x]` cita a seção que sustenta.
- Item `{humano}` (CHK012) resolvido pelo dono do produto: `dec-061`.
- Gaps, ambiguidades e conflito deste checklist (CHK008, CHK014, CHK019) resolvidos pelas decisões `dec-035` a `dec-037`; nenhum aberto.
