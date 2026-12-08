# Security Checklist: Assistente do acervo na API (chat-engine)

**Purpose**: validar a qualidade dos requisitos de segurança e privacidade do assistente (autorização, injeção por conteúdo recuperado, ações com confirmação, envio ao provedor remoto, log e exibição). Valida os requisitos escritos, não a implementação.
**Created**: 2026-12-08
**Feature**: [spec.md](../spec.md)

## Autorização e superfície

- [x] CHK001 - Está definido, por rota, quando o token do app é obrigatório e quando o cabeçalho `Origin` é recusado? [Completude, Spec §FR-027; contracts/chat-http.md, "Autorização"] {auto}
- [x] CHK002 - O comportamento sem token, com token errado e com token não configurado tem códigos distintos? [Clareza, contracts/chat-http.md (`app_token_invalid` 401, `assistant_not_configured` 503)] {auto}
- [x] CHK003 - O requisito de que o token nunca apareça em resposta nem em log está escrito? [Completude, contracts/chat-http.md, "Autorização"; plan.md, CE-SEC-06] {auto}
- [x] CHK004 - A proteção do índice de teste (`require_real_index`) na pergunta e na confirmação está definida? [Cobertura, contracts/chat-http.md; research.md, Decision 14; plan.md, CE-SEC-08] {auto}
- [x] CHK005 - O requisito de credencial própria da `chat-gateway` (restrita a conversas `read_only`, sem o token do app) está atribuído a quem vai cumpri-lo? Está só registrado no plan como obrigação futura. [Assumption, plan.md, CE-SEC-10; Spec §FR-026] {humano} — resolvido pela decisão `dec-062` (`block-002`, tarefa 9.2; opção recomendada aceita pelo dono do produto): obrigação atribuída à feature `chat-gateway` (`docs/roadmap.md`, item 15; `contracts/chat-http.md`, "Obrigações do consumidor"); nada a implementar nesta feature

## Conteúdo não confiável e injeção

- [x] CHK006 - O requisito de rotular e delimitar todo trecho recuperado como conteúdo não confiável é verificável (campo `content_notice`, serialização em JSON, regra no prompt)? [Mensurabilidade, Spec §FR-014; contracts/chat-tools.md; plan.md, CE-SEC-01] {auto}
- [x] CHK007 - Está especificado que conteúdo recuperado não tem autoridade para chamar ferramentas nem criar propostas, com teste de aceitação? [Completude, Spec §FR-014, §US6 cenário 1, §SC-003] {auto}
- [x] CHK008 - A validação de argumentos de ferramenta (nome desconhecido, esquema inválido, escopo) define resultado e proíbe execução? [Completude, Spec §FR-012, §SC-004; contracts/chat-tools.md, "Resultado de erro"] {auto}
- [x] CHK009 - O erro de validação cita só o nome do campo, nunca o valor (evita ecoar conteúdo hostil)? [Clareza, contracts/chat-tools.md, `invalid_arguments`; plan.md, CE-SEC-02] {auto}
- [x] CHK010 - Os limites contra laço e custo descontrolado (rodadas, chamadas, propostas, tamanho de resultado) estão quantificados? [Mensurabilidade, Spec §FR-013; research.md, Decision 13; plan.md, CE-SEC-03] {auto}

## Ações e consentimento

- [x] CHK011 - É inequívoco que a única via de execução é a rota de confirmação, e que texto do modelo, da conversa ou de trecho não confirma nada? [Clareza, Spec §FR-023, §US5 cenário 6; contracts/chat-http.md, `.../confirm`] {auto}
- [x] CHK012 - A revalidação na confirmação (documento, escopo, projeto arquivado) e o destino em falha estão definidos? [Completude, Spec §FR-022, §FR-024, §Clarifications Q4; contracts/chat-http.md, `.../confirm` item 5] {auto}
- [x] CHK013 - O modo `read_only` proíbe oferecer, criar e confirmar propostas, com critério mensurável (zero ferramentas de proposta, zero propostas)? [Mensurabilidade, Spec §FR-026, §SC-010; contracts/chat-http.md, `.../confirm` item 2] {auto}
- [x] CHK014 - A lista de ações possíveis é fechada (converter e reprocessar) e excluídas outras? [Clareza, Spec §FR-021, §Fronteira de escopo "Fora de escopo"] {auto}

## Privacidade e saída de dados

- [x] CHK015 - Está definido exatamente o que pode sair da máquina para o provedor remoto (pergunta, histórico, trechos) e o que nunca sai (arquivo, Markdown completo)? [Completude, Spec §FR-028; plan.md, Constitution Check I] {auto}
- [x] CHK016 - O requisito de não registrar em log texto de perguntas, respostas, trechos, argumentos e resultados é verificável por teste de higiene? [Mensurabilidade, Spec §FR-028; research.md, Decision 17; plan.md, CE-SEC-05] {auto}
- [x] CHK017 - O dever do cliente de exibir texto do modelo, `passage.text` e `reason` sem executar HTML/script e sem carregar recurso remoto está no contrato, com a razão (exfiltração)? [Cobertura, contracts/chat-http.md, `Message`, `Annotations`, `ActionProposal`; plan.md, CE-SEC-07] {auto}
- [x] CHK018 - O significado de `verified` está delimitado para não ser lido como "fato confirmado"? [Clareza, Spec §FR-016; contracts/chat-http.md, "`status = verified` significa só que..."; plan.md, CE-SEC-09] {auto}
- [x] CHK019 - Os requisitos tratam o volume e a duração do que fica gravado no banco (texto de perguntas, respostas e trechos de documentos em `chat_*`)? Não há política de retenção, limite de tamanho por conversa nem menção a criptografia em repouso; só se declara que não há backup próprio. [Gap, Spec §FR-002 e "Decisões de infraestrutura"] {humano} — resolvido pela decisão `dec-063` (`block-003`, tarefa 9.2; opção recomendada aceita pelo dono do produto): retenção, limite de tamanho e criptografia em repouso de `chat_*` fora de escopo (spec.md, "Decisões de infraestrutura"); obrigação da `desktop-chat` de oferecer apagar conversas (`docs/roadmap.md`, item 14)
- [x] CHK020 - Há requisito de teto de custo ou de gerações simultâneas entre conversas (várias conversas chamando o provedor ao mesmo tempo)? A spec limita uma geração por conversa e deixa teto de custo e limite de requisições para a `chat-gateway`; nada cobre o app desktop. [Gap, Spec §FR-007 e "Fica para a `chat-gateway`"] {humano} — resolvido pela decisão `dec-064` (`block-004`, tarefa 9.2; opção recomendada aceita pelo dono do produto): sem teto de custo nem de gerações simultâneas nesta feature; a `desktop-chat` mostra o custo acumulado e o teto de custo fica com a `chat-gateway` (`docs/roadmap.md`, itens 14 e 15)

## Veracidade como requisito de segurança

- [x] CHK021 - O requisito de conferência de números é coerente entre FR-018, US3 e a regra de comparação? FR-018 e US3 falam em números "da ferramenta de estatísticas", mas a regra aceita qualquer numeral presente em qualquer resultado de ferramenta (inclusive texto de trechos). [Conflict, Spec §FR-018, §US3 cenário 2; research.md, Decision 4 passo 4] {auto} — resolvido pela decisão `dec-034` (tarefa 1.1): base de verificação só com numeral estruturado do servidor e status `passage_text_only`; alterados spec.md (FR-018, US3, SC-002, Clarifications), research.md (Decision 4), data-model.md (`chat_tool_calls.result`), contracts/chat-tools.md (regra 3 e resultado de `get_collection_stats`), contracts/chat-http.md (`Annotations.numbers[]`) e quickstart.md (cenário 5)
- [x] CHK022 - A regra de isenção (anos de 4 dígitos entre 1000 e 2999, números dentro de `[ref:N]`) e a aceitação de falsos positivos estão explícitas? [Clareza, Spec §FR-018, §Clarifications Q1; research.md, Decision 4] {auto}
- [x] CHK023 - O requisito de "nunca deduzir número de página" tem representação no contrato (`page_kind = unknown`)? [Completude, Spec §FR-017; contracts/chat-http.md, `Annotations`] {auto}

## Notes

- Items `{auto}` resolvidos pelo agente contra spec, plan, research e contratos; `[x]` cita a seção que sustenta.
- Items `{humano}` (CHK005, CHK019, CHK020) resolvidos pelo dono do produto: `dec-062`, `dec-063` e `dec-064`.
- Conflito CHK021 resolvido pela decisão `dec-034`; CHK019 e CHK020 não geraram tarefa de implementação (fora de escopo e sem teto, respectivamente); nenhum gap ou conflito aberto.
