# UX Checklist: Assistente do acervo na API (chat-engine)

**Purpose**: validar a qualidade dos requisitos que moldam a experiência do consumidor (`desktop-chat` e `chat-gateway`): avisos, estados, anotações e mensagens em português. A feature não tem tela; a tela é da `desktop-chat`. Valida os requisitos escritos, não a implementação.
**Created**: 2026-12-08
**Feature**: [spec.md](../spec.md)

## Mensagens e avisos

- [x] CHK001 - Todas as mensagens de erro e aviso voltadas ao usuário são exigidas em português e no formato de erro das demais rotas `/v1`? [Completude, Spec §FR-036, §FR-032; contracts/chat-http.md, "Avisos"] {auto}
- [x] CHK002 - Cada aviso tem código, condição de disparo e é posto pelo servidor, independente do que o modelo escreveu? [Clareza, Spec §FR-019, §FR-030; contracts/chat-http.md, tabela "Avisos"] {auto}
- [x] CHK003 - Cobertura parcial e índice vazio têm comportamento exigido na resposta e aviso estruturado? [Cobertura, Spec §FR-019, §US3 cenários 3 e 4, §SC-008; contracts/chat-http.md, `partial_coverage`/`empty_index`] {auto}
- [x] CHK004 - O requisito de explicação ao usuário quando o assistente está indisponível diz a razão (sem chave, aviso não aceito, Ollama fora, sem suporte a ferramentas)? [Completude, Spec §FR-004, §Edge Cases; contracts/chat-http.md, `assistant_unavailable`] {auto}

## Estados e anotações

- [x] CHK005 - Os estados da mensagem (gerando, concluída, interrompida, erro, incompleta) e o motivo de cada um estão definidos de modo distinguível? [Clareza, Spec §FR-003; contracts/chat-http.md, `Message.status`/`status_reason`; research.md, Decision 16] {auto}
- [x] CHK006 - A posição das anotações (unidade, base e relação com o texto) é inequívoca para o cliente aplicá-las? [Clareza, Spec §FR-005, §FR-018; contracts/chat-http.md, "posição em code points no `content`"] {auto}
- [x] CHK007 - A exibição de "página desconhecida" é exigida quando não há página, sem número deduzido? [Completude, Spec §FR-017, §US1 cenário 3; contracts/chat-http.md, `page_kind`] {auto}
- [x] CHK008 - Os estados de custo aparecem como estados próprios, com contagem de mensagens sem custo calculado? [Clareza, Spec §US4 cenário 2, §FR-020; contracts/chat-http.md, `Conversation.cost`] {auto}
- [x] CHK009 - Há requisito para citação cujo documento mudou, sumiu ou foi removido depois da resposta? [Cobertura, Spec §Edge Cases; contracts/chat-http.md, `document_state`, `outdated`, `document_absent`] {auto}
- [x] CHK010 - O que o usuário vê enquanto a resposta está em ferramentas (sem texto por vários segundos) é requisito? O contrato oferece o evento `tool_round` (nome e resultado da chamada) mas nenhum requisito diz que ele deve ser mostrado como indicação de progresso; a tela é da `desktop-chat`. [Assumption, contracts/chat-http.md, evento `tool_round`; Spec §Fronteira de escopo "Fica para a `desktop-chat`"] {humano} — resolvido pela decisão `dec-065` (`block-005`, tarefa 9.2; opção recomendada aceita pelo dono do produto): obrigação da `desktop-chat` de mostrar `tool_round` como indicação de progresso, com critério de aceite (`docs/roadmap.md`, item 14; `contracts/chat-http.md`, "Obrigações do consumidor")

## Fluxos de interação

- [x] CHK011 - O requisito de cancelar a geração, de recusar pergunta concorrente e de apagar durante geração tem resultado definido para o usuário? [Cobertura, Spec §FR-006, §FR-007; contracts/chat-http.md, `conversation_busy`, `.../cancel`] {auto}
- [x] CHK012 - A confirmação e a recusa de proposta mostram ao usuário o que será feito (tipo, documento, motivo) e o resultado depois? [Completude, Spec §US5, §FR-021; contracts/chat-http.md, `ActionProposal`] {auto}
- [x] CHK013 - O recorte do histórico longo avisa o usuário e preserva a pergunta corrente? [Clareza, Spec §FR-030; research.md, Decision 7; contracts/chat-http.md, `history_trimmed`] {auto}
- [x] CHK014 - A visibilidade de conversas de projeto arquivado (legíveis, sem novas perguntas) e do escopo "todos os projetos" (só ativos) está definida? [Cobertura, Spec §FR-033, §US2 cenário 2; contracts/chat-http.md, `GET /v1/conversations`] {auto}
- [x] CHK015 - O requisito "mostrar o trecho citado ao lado" e "não apresentar `verified` como fato confirmado" é mensurável para a `desktop-chat`? Está como obrigação do cliente no contrato, mas nenhum critério de aceite da `desktop-chat` o referencia ainda (a spec dela não existe). [Dependency, contracts/chat-http.md, `Annotations`; Spec §Fronteira de escopo] {humano} — resolvido pela decisão `dec-066` (`block-006`, tarefa 9.2; opção recomendada aceita pelo dono do produto): critérios de aceite obrigatórios na spec da `desktop-chat` para "mostrar o trecho citado ao lado" e "não apresentar `verified` como fato confirmado" (`docs/roadmap.md`, item 14; `contracts/chat-http.md`, "Obrigações do consumidor")

## Notes

- Items `{auto}` resolvidos pelo agente contra spec, research e contratos; `[x]` cita a seção que sustenta.
- Items `{humano}` (CHK010 e CHK015) resolvidos pelo dono do produto (`dec-065` e `dec-066`): viram obrigações da `desktop-chat`, com critério de aceite.
- Nenhum `[Gap]`, `[Ambiguity]` ou `[Conflict]` aberto neste domínio.
