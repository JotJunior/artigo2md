# API Checklist: Índice do acervo no app desktop (desktop-index)

**Purpose**: Validar a qualidade dos requisitos de consumo dos contratos da API do índice, de tratamento de erros e de integração com o worker de embeddings (processo externo).
**Created**: 2026-12-10
**Feature**: [spec.md](../spec.md)

## Contratos consumidos

- [x] CHK001 - Todas as rotas consumidas estão listadas numa tabela única com fonte rastreável e a restrição de que nada fora dela é chamado? [Completude, Spec §Contratos consumidos] {auto}
- [x] CHK002 - Para cada rota há os campos de corpo/resposta e os códigos de status relevantes citados da fonte, sem campos supostos? [Completude, Spec §Contratos consumidos, linhas de status, documentos, amostra, carga completa, retry, settings] {auto}
- [x] CHK003 - O requisito de exibição dos números exige usar o valor da API, sem recalcular nem completar? [Clareza, Spec §FR-016] {auto}
- [x] CHK004 - A relação aritmética entre contagens (`eligible`, `total`) está declarada como regra do contrato, e não como cálculo do app? [Consistência, Spec §Contratos consumidos (status), US1 cenário 2] {auto}
- [x] CHK005 - O corpo da confirmação da carga completa (`confirm` literal e `sample_request_id`) e sua origem (resultado da amostra) estão definidos? [Completude, Spec §FR-026] {auto}
- [x] CHK006 - O requisito de idempotência/repetição (carga completa, retry, amostra) define que o pedido repetido é tratado como o mesmo pedido? [Clareza, Spec §FR-026, FR-029, US5 cenário 4, US6 cenário 4] {auto}
- [x] CHK007 - O requisito de proposta da amostra proíbe o app de escolher documentos e define o uso de corpo ausente? [Clareza, Spec §FR-023] {auto}
- [x] CHK008 - O limite de 100 ids por nova tentativa e a semântica de "sem lista = todos os falhos" estão alinhados entre a tabela de contratos e o FR? [Consistência, Spec §Contratos consumidos (retry), FR-029] {auto}

## Erros e estados limites

- [x] CHK009 - Os códigos de erro relevantes estão enumerados com o status HTTP, e o envelope de erro está identificado? [Completude, Spec §Contratos consumidos (Erros relevantes)] {auto}
- [x] CHK010 - O requisito de exibição de erros exige usar a `message` em português do envelope e proíbe texto bruto de rede/driver? [Clareza, Spec §FR-031] {auto}
- [x] CHK011 - Há tratamento definido para `index_queue_unavailable` (orientar iniciar a infraestrutura) e para 404 de projeto inexistente? [Cobertura, Spec §FR-031] {auto}
- [x] CHK012 - Os requisitos para `database_unavailable`, `index_test_scope` e API fora do ar definem mensagem, ausência de números inventados e isolamento do restante do projeto? [Completude, Spec §FR-021, US1 cenário 8] {auto}
- [x] CHK013 - O tratamento de 409 (`invalid_transition`, `index_sample_required`, `project_archived`) define exibir o motivo e recarregar o status? [Completude, Spec §FR-027, Edge Cases "Dois pedidos concorrentes"] {auto}
- [x] CHK014 - A recusa por troca de amostra entre abertura e confirmação tem fluxo definido (recarregar, informar, pedir nova confirmação), sem depender de um código HTTP específico na spec? [Cobertura, Spec §US5 cenário 6, FR-026; código real tratado no plano] {auto}
- [x] CHK015 - A divergência spec↔contrato sobre o código HTTP da troca de amostra (a spec fala em 409 em FR-027; o plano registra 422) está identificada e resolvida em artefato rastreável? [Conflict, Spec §FR-027 vs Plan §Constitution Check (V) e research Decision 9] {auto} — Corrigido em spec.md (tarefa 1.4): FR-027, US5-6 e a tabela de contratos dizem 422 `validation_failed` (`http-index.md` 298 e 312-313; `api/routes/index.py` 330-331).
- [x] CHK016 - FR-034 diz "exceto o que FR-013 decidir, se a opção B for escolhida", mas a Clarificação de 2026-12-10 e FR-013 escolheram não alterar a CLI (opção A); o texto residual de FR-034 é consistente com FR-013? [Conflict, Spec §FR-034 vs §FR-013 e Clarifications] {auto} — Resolvido (tarefa 1.3): a ressalva foi removida de FR-034, que agora é categórico; as menções restantes a "opção B" são da Clarificação sobre "Indexar mesmo assim" (dec-010), outra pergunta.

## Worker de embeddings e processos externos

- [x] CHK017 - O mapeamento entre códigos de saída do worker/download e mensagens em português está enumerado (3, 4, 5, 1, 2)? [Completude, Spec §Contratos consumidos (Worker), FR-004, FR-008, FR-011] {auto}
- [x] CHK018 - A lacuna "API não informa presença de worker" está declarada, com o requisito substituto (aviso + confirmação) em vez de inferência? [Clareza, Spec §Lacunas conhecidas, FR-022] {auto}
- [x] CHK019 - A lacuna de estado dos modelos no cache está declarada e o requisito substituto (registro do último download concluído, sem conferir o cache) está definido, inclusive o descarte do registro em saída 1? [Clareza, Spec §Lacunas conhecidas, FR-013, Clarifications] {auto}
- [x] CHK020 - Requisitos de ciclo de vida do processo (parada com calma, força, ausência de órfãos, parada ao fechar o app, detecção de processo remanescente) estão especificados? [Completude, Spec §FR-003, FR-006, FR-007] {auto}
- [x] CHK021 - Os limites do app sobre workers iniciados por fora (não enxergar, não encerrar, não impedir indexar) estão definidos sem ambiguidade? [Clareza, Spec §FR-007, FR-022, Edge Cases "Worker iniciado por fora do app"] {auto}
- [x] CHK022 - A ausência de eventos do índice e de rota de cancelamento está declarada como lacuna e traduzida em requisito (consulta periódica; sem ação de cancelar)? [Cobertura, Spec §Lacunas conhecidas, FR-018, Fora de escopo] {auto}
- [x] CHK023 - O requisito de não alterar rotas, mensagens, fila e CLI é verificável? [Mensurabilidade, Spec §FR-034, US8 cenário 3] {auto}
- [ ] CHK024 - O prazo de 60 s para encerramento do worker (`[PROPOSTA — a validar na medição]`) tem critério de validação definido antes de virar requisito firme? [Assumption, Spec §SC-005] {humano}

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`/`[Conflict]`)
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto
- CHK016 e um `[Conflict]` textual na spec: destino `/clarify` (ajustar FR-034 para a opcao A ja escolhida)
