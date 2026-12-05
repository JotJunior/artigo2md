# API Checklist: Índice local do acervo, por projeto (document-index)

**Purpose**: Validar a qualidade dos requisitos dos contratos HTTP e de fila da feature: completude de rotas, erros, idempotência, paginação, concorrência, versionamento, consistência entre spec e contratos e observabilidade. Não testa implementação.
**Created**: 2026-12-04
**Feature**: [spec.md](../spec.md) · [contracts/http-index.md](../contracts/http-index.md) · [contracts/queue-index.md](../contracts/queue-index.md)

Siglas das referências: `HTTP` = contracts/http-index.md; `QUEUE` = contracts/queue-index.md; `DM` = data-model.md; `Plan` = plan.md.

## Contratos e completude

- [x] CHK001 - Cada operação exigida por FR-041 (status, amostra, confirmação da carga completa, indexar, tentar de novo, buscar, apagar com confirmação) tem rota, método, entrada e saída definidos? [Completude, Spec §FR-041; HTTP §GET index, §POST sample, §POST full-load, §POST /v1/documents/{id}/index, §POST retry, §POST search, §DELETE index] {auto}
- [x] CHK002 - A tabela de erros novos traz `code`, status HTTP e mensagem em português, e justifica por que `broker_unavailable` não é reaproveitado? [Clareza, HTTP §Erros novos] {auto}
- [x] CHK003 - O formato de erro (`{"error": {"code", "message"}}`) e a convenção de nomes (snake_case, rotas em inglês, segmentos kebab-case) estão fixados com base no padrão existente? [Consistência, HTTP preâmbulo; Plan §Convenções de Borda; Spec §FR-041] {auto}
- [x] CHK004 - Cada rota tem a lista de respostas de erro enumerada? Só `GET index`, `POST sample`, `POST full-load`, `POST search` e `DELETE index` as listam; `POST /v1/documents/{id}/index`, `POST index/retry`, `PATCH index/settings`, `POST index/rebuild`, `GET index/documents`, `GET index/sample` e `GET sample-proposal` não dizem quais erros (404, 409, 422, 503) podem devolver. [Gap, HTTP §POST /v1/documents/{id}/index, §retry, §PATCH settings, §rebuild] {auto} — resolvido (tarefa 2.5): seção "Error Responses" em todas as rotas; matriz em Quickstart Scenario 18.
- [x] CHK005 - A listagem `GET /index/documents` define paginação ou teto de itens? O contrato devolve "um item por documento" sem limite, e a listagem de documentos do projeto não tem tamanho máximo declarado. [Gap, HTTP §GET index/documents] {auto} — resolvido (tarefa 2.6): `limit` 1–500 (padrão 100), `offset`, `state`, ordenação por `document_id` e `total` (`[PROPOSTA]`); Quickstart Scenario 19.
- [x] CHK006 - Padrão e teto de resultados, de candidatos reordenados e de tamanho da consulta estão definidos com valores? [Mensurabilidade, Spec §FR-013, §FR-018; HTTP §POST search (`limit` 1-50 padrão 10; `rerank_top_n` 0-50 padrão 20; `query` 1-1000)] {auto}
- [x] CHK007 - Os campos da resposta de busca cobrem tudo que FR-014 exige (documento com identificador e nome, página/intervalo/desconhecida, texto, origem do acerto, pontuações, passou por reordenação, desatualizado)? [Consistência, Spec §FR-014 × HTTP §POST search (Response)] {auto}
- [x] CHK008 - As contagens do status e as invariantes (`eligible = indexed + failed + pending + in_progress + outdated`; `total = eligible + not_eligible + absent`) são consistentes entre a spec e o contrato? [Consistência, Spec §FR-020 × HTTP §GET index (invariante)] {auto}
- [x] CHK009 - O contrato declara os idiomas com qualidade garantida (português e inglês) e que os demais têm qualidade não garantida? [Completude, Spec §FR-019, Clarifications; HTTP preâmbulo ("Idiomas")] {auto}

## Comportamento, idempotência e concorrência

- [x] CHK010 - A idempotência de indexar um documento está definida para repetição do pedido, run ativa e documento já indexado com resultado e modelo vigentes (200 com `active_run_id`, sem run nova)? [Completude, Spec §FR-009, §FR-010; HTTP §POST /v1/documents/{id}/index] {auto}
- [x] CHK011 - O comportamento de repetição está definido para os demais pedidos que criam trabalho? Faltam regras para `POST sample` depois de uma amostra já concluída (só "em curso" gera 409 `invalid_transition`), `POST full-load` repetido depois de iniciado, e `retry`/`rebuild` com pedido anterior ainda em curso. [Ambiguity, HTTP §POST sample (Error Responses), §POST full-load, §POST retry, §POST rebuild] {auto} — resolvido: decisão do operador em 2026-12-04 (block-009, dec-041/dec-044), opção d: regra mista (HTTP por rota; DM §Regras de repetição; Spec US3 c.7, US4 c.7-9, US5 c.10).
- [x] CHK012 - O que a busca devolve quando o semáforo de buscas simultâneas está cheio (espera, 503, novo código `429`) está especificado? O contrato cita o semáforo, mas não a resposta nem o código de erro correspondente. [Gap, HTTP §POST search (bullet do semáforo); Plan §Fluxos principais 2] {auto} — resolvido (tarefa 2.7, `[PROPOSTA]`): espera de até 1000 ms e 503 `search_busy` (novo, distinto de `search_unavailable`); Quickstart Scenario 20.
- [x] CHK013 - A degradação da busca é explícita e mensurável: campos `keyword`/`semantic`/`rerank` por parte, avisos em português, `reranked=false` e 503 `search_unavailable` só quando as duas partes falham? [Cobertura, Spec §FR-017, SC-011; HTTP §POST search (Response e bullets)] {auto}
- [x] CHK014 - A cobertura do índice é obrigatória em toda resposta de busca, inclusive "0 de Y"? [Completude, Spec §FR-016; HTTP §POST search (`coverage` sempre presente)] {auto}
- [x] CHK015 - A regra de projeto arquivado distingue escrita recusada (409 `project_archived`) de leitura de status permitida? [Clareza, Spec §FR-035; HTTP §Regras transversais] {auto}
- [x] CHK016 - A regra "escrita em projeto arquivado → 409 `project_archived`" é compatível com apagar o índice (`DELETE /index`) e o próprio projeto arquivado (`DELETE /projects/{id}`)? O texto lista `DELETE` como escrita recusada, mas não diz se o usuário pode limpar o índice de um projeto arquivado nem excluí-lo. [Ambiguity, HTTP §Regras transversais × §DELETE index × §Alteração em DELETE project; Spec §FR-035] {auto} — resolvido: decisão do operador em 2026-12-04 (block-010, dec-042/dec-044), opção a: `DELETE /index` e `DELETE /projects/{id}` permitidos em projeto arquivado, sempre sob a trava (HTTP §Regras transversais; Spec FR-035, US5 c.11-12).
- [x] CHK017 - O progresso de uma indexação em curso e o histórico de início, fim e falha são consultáveis por contrato e por rota existente? [Cobertura, Spec §FR-022; HTTP §GET index (`current_request`); DM §Alteração em `history_events`; rota existente `GET /projects/{id}/history` em `src/artigo2md/api/routes/results.py:134`] {auto}

## Trava e confirmação (contrato)

- [x] CHK018 - Recusa e confirmação da trava estão definidas ponta a ponta: corpo do 409 com token, contagens e validade, cabeçalhos de confirmação, nova confirmação quando a contagem muda, 204 em sucesso? [Completude, Spec §FR-028, §FR-029; HTTP §DELETE index] {auto}
- [x] CHK019 - A reindexação em massa usa a mesma trava e os mesmos cabeçalhos, e o reprocessamento de um documento não aciona a trava? [Consistência, Spec §FR-031, §FR-032; HTTP §POST rebuild, §POST /v1/documents/{id}/index ("Não aciona a trava")] {auto}
- [x] CHK020 - O formato da recusa do `DELETE /projects/{id}` com índice está descrito? O contrato só diz que "passa a exigir os mesmos cabeçalhos"; não diz se o 409 e o objeto `confirmation` são os mesmos do `DELETE /index` nem qual `operation` (`delete_project`) vale. [Ambiguity, HTTP §Alteração em DELETE project × §DELETE index; DM §IndexRemovalConfirmation] {auto} — resolvido (tarefa 2.8, `[PROPOSTA]`): mesmo 409 e mesmo objeto `confirmation` com `operation = delete_project`, mesmos três cabeçalhos; HTTP §Alteração em DELETE project; Quickstart Scenario 21.
- [x] CHK021 - **Confirmar**: o operador aceita que o `DELETE /v1/projects/{id}` existente passe a devolver 409 quando há índice, sem que o app desktop tenha, nesta feature, tela de confirmação (o app recebe só a mensagem em português)? [Risco, Plan §Riscos ("DELETE de projeto com índice passa a pedir confirmação"); Spec §Escopo ("não cria ... tela do app desktop")] {humano} — decisao do operador, dec-036, 2026-12-04: aceito.
## Fila e mensagens (contrato)

- [x] CHK022 - Topologia, envelopes, limites de tamanho, domínio dos campos e versão de esquema estão definidos para `index_batch`, `batch_embedded`, `batch_failed` e os dois RPCs? [Completude, Spec §FR-006; QUEUE §Topologia nova, §Envelope comum, mensagens e RPCs] {auto}
- [x] CHK023 - Cada código de falha da fila tem regra de nova tentativa e destino (retry, dead, requeue sem contar tentativa)? [Clareza, Spec §FR-006, §FR-043; QUEUE §Códigos] {auto}
- [x] CHK024 - A política do consumidor de eventos define o que é descartado, o que repete (só banco indisponível) e o que marca a run `failed`? [Consistência, QUEUE §Política do consumidor] {auto}
- [x] CHK025 - O prazo de `batch_timeout`, que marca a run `failed` e libera a nova tentativa (FR-023), tem valor definido? O contrato registra "valor pendente" e sem ele a recuperação de runs travadas não é verificável. [Ambiguity, QUEUE §Política do consumidor e §Códigos (`batch_timeout`); Spec §FR-023] {auto} — resolvido (tarefa 2.4): `ARTIGO2MD_INDEX_BATCH_TIMEOUT`, proposta de 600 s sem evento da run, configurável; valor final da tarefa 12.1.

## Versionamento e mensurabilidade

- [x] CHK026 - As rotas novas ficam sob o prefixo `/v1` e as mensagens de fila trazem `schema_version`, com recusa de versão desconhecida (`unsupported_schema_version`)? [Completude, HTTP preâmbulo; QUEUE §Envelope comum e §Códigos] {auto}
- [x] CHK027 - Há regra de evolução do contrato (o que muda sem nova versão e o que exige `/v2` ou `schema_version` 2) para as features `chat-engine` e `desktop-chat`, que só podem usar o que o contrato expõe? A spec fixa a restrição de uso, mas nenhum documento define a política de mudança compatível. [Gap, Spec §FR-041; HTTP preâmbulo] {auto} — resolvido (tarefa 2.9, `[PROPOSTA]`): HTTP §Política de evolução do contrato (remetida de QUEUE e citada em Spec FR-041); Quickstart Scenario 22.
- [x] CHK028 - O alvo SC-003 (95% das buscas em 2 s) é mensurável? O projeto de referência está definido só como "PDFs de teste do repositório" e o número de documentos e de trechos é adiado para a tarefa de medição; a spec pede que o plan o registre. [Gap, Spec §SC-003; Plan §Performance Goals; research.md Decision 8 ("Projeto e computador de referência")] {auto} — resolvido (tarefa 2.10): método de montagem registrado em research.md Decision 8, computador por apontamento a ram-measurement.md, números só pela tarefa 12.3.
- [x] CHK029 - Todo valor numérico operacional é rotulado como proposta, com justificativa e possibilidade de configuração, sem apresentar proposta como medição? [Clareza, research.md Decision 8; HTTP preâmbulo; QUEUE preâmbulo; Spec §SC-001 ("alvo de partida")] {auto}
- [x] CHK030 - O gate de cobertura de cenários da spec não encontrou FR sem cenário associado? [Cobertura, `requirement-coverage.sh spec.md` → `requirements=43|covered=43|errors=0`] {auto}

## Notes

- Items `{auto}` resolvidos pelo agente (`[x]` com citação, ou `[ ]` com marcador `[Gap]`/`[Ambiguity]`/`[Conflict]`).
- Item `{humano}` (CHK021) resolvido pelo operador em 2026-12-04 (dec-036): `[x]`, aceito como esta.
- Destinos: `[Ambiguity]` (CHK011, CHK016, CHK020, CHK025) vão para `/clarify`; `[Gap]` (CHK004, CHK005, CHK012, CHK027, CHK028) viram tarefas de requisito em `/create-tasks`.
