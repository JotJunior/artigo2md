# UX Checklist: Gestão de projetos no app desktop (desktop-projects)

**Purpose**: validar a qualidade dos requisitos de interface (estados, fluxos, feedback, acessibilidade) da área "Projetos". Valida os REQUISITOS, não a implementação.
**Created**: 2026-11-26
**Feature**: [spec.md](../spec.md) · [plan.md](../plan.md) · [data-model.md](../data-model.md)

## Estados e feedback

- [x] CHK001 - O estado vazio da lista de projetos está definido, com a ação "Novo projeto"? [Completude, Spec §US1-1, FR-003, FR-004] {auto}
- [x] CHK002 - O estado de um projeto aberto que ainda não tem fontes ou documentos está definido? [Gap] — a spec só define o vazio da lista de projetos (§US1-1) e "pasta sem PDFs" (§US2-3); nenhum requisito descreve a tela de um projeto sem fontes. {auto} — Resolvido na spec: FR-036 (execute-task FASE 1, 2026-11-26).
- [x] CHK003 - O indicador de carregamento da lista de projetos, da árvore e da abertura do Markdown está definido? [Gap] — FR-017 cobre progresso só de cópia e listagem, e FR-034 só o botão desabilitado de "Processar"; busca textual por "carregando"/"indicador" na spec: nenhum resultado. {auto} — Resolvido na spec: FR-037 (execute-task FASE 1, 2026-11-26).
- [x] CHK004 - O estado "API indisponível" tem mensagem em português e ação definidas, sem bloquear o resto do app? [Completude, Spec §FR-003, Edge Cases "API indisponível"] {auto}
- [x] CHK005 - Os seis status da API têm rótulo em português e marca visual que não depende só de cor? [Clareza, Spec §FR-023, SC-007; Data-model §tabela de status (rótulos "Não processado", "Na fila", "Em processamento"…)] {auto}
- [x] CHK006 - O comportamento para um valor de status desconhecido está definido? [Cobertura, Spec §FR-023 ("Status desconhecido")] {auto}
- [x] CHK007 - Os estados habilitado e desabilitado de "Processar" (projeto e documento), com a explicação do desabilitado, estão definidos? [Completude, Spec §FR-030, US7-2, US7-4, US7-6] {auto}
- [x] CHK008 - O progresso de cópia e listagem tem formato definido ("n de total")? [Clareza, Spec §FR-017, US5-7; Plan §Decision 8 em research (fases listing/copying/registering)] {auto}
- [x] CHK009 - "Janela responsiva" está quantificado com um limite objetivo (ex.: tempo máximo de resposta a clique)? [Ambiguity, Spec §FR-017, FR-026, SC-002] — os três usam "continua respondendo"/"sem travar" sem número; só os tempos totais (10 s, 3 s) são numéricos. {auto} — Resolvido na spec: FR-038 (execute-task FASE 1, 2026-11-26).

## Fluxos de interação

- [x] CHK010 - A escolha "Indicar no lugar" / "Copiar para o projeto" está definida como obrigatória e sem padrão silencioso? [Clareza, Spec §FR-012, US2-1; Plan §Mapa FR→componente (ModeDialog sem padrão pré-selecionado)] {auto}
- [x] CHK011 - O cancelamento do diálogo nativo (nada registrado, sem mensagem de erro) está definido? [Cobertura, Spec §US2-5, Contracts/commands.md `pick_source` devolve `null`] {auto}
- [x] CHK012 - A confirmação de arquivar informa a consequência (cancelamento dos jobs não finalizados) antes da ação? [Completude, Spec §FR-007, US1-8] {auto}
- [x] CHK013 - Está definido se a pessoa pode cancelar uma cópia ou listagem grande em andamento? [Gap] — FR-017 exige só progresso; nem a spec nem `contracts/commands.md` descrevem cancelamento da operação. Decidir se entra no escopo é do dono do produto. {humano} — RESPONDIDO pelo operador (block-004 / dec-042, 2026-11-27): incluir o cancelamento; requisito em FR-047, cenários US5-12 a US5-14, SC-012 e `cancel_operation` `[PROPOSTA]` em `contracts/commands.md`.
- [x] CHK014 - O comportamento ao iniciar uma segunda adição (pasta/arquivo/soltar) enquanto outra está em andamento está definido na spec? [Gap] — só aparece em Research §Decision 8 ("uma operação de adicionar por vez", `operationInProgress`); a spec define essa trava apenas para "Processar" (FR-034). {auto} — Resolvido na spec: FR-039 (execute-task FASE 1, 2026-11-26).
- [x] CHK015 - O arrastar e soltar tem destaque durante o arraste, regra para itens ignorados e mensagem quando não há projeto ativo? [Completude, Spec §FR-018, FR-019, US6-2, US6-3, US6-4] {auto}
- [x] CHK016 - Está definido se "Atualizar pasta" é oferecido para fontes copiadas? [Ambiguity, Spec §FR-011, US2-6] — a spec fala em "mesma pasta já registrada" sem restringir ao modo; `contracts/commands.md` (`refresh_source`) só aceita `folder` + `in_place` e devolve `notFound` nos demais casos. O app não guarda o caminho do original da cópia (Spec §Fonte). Destino: `/clarify`. {auto} — Resolvido na spec: FR-011 e US2-6 (execute-task FASE 1, 2026-11-26).
- [x] CHK017 - A ordenação e a hierarquia da árvore (raiz por fonte, pastas antes de arquivos, ordem sem diferenciar caixa) estão definidas? [Clareza, Spec §FR-022, US3-1, US3-5, US3-8] {auto}
- [x] CHK018 - Está definido se o estado de interface (pastas expandidas, filtro "Mostrar arquivados") persiste ao trocar de projeto ou reabrir o app? [Gap] — nenhuma menção a persistência desses estados na spec, no plan ou no data-model; é preferência de produto. {humano} — RESPONDIDO pelo operador (block-004 / dec-043, 2026-11-27): não persistir; o estado de interface vale só na sessão (FR-049); sem código.
- [x] CHK019 - A troca rápida de projeto durante uma consulta tem requisito que impeça mostrar dados de outro projeto? [Cobertura, Spec §FR-022, Edge Cases "Troca rápida entre projetos"] {auto}
- [x] CHK020 - A mensagem de "Arquivo não encontrado no disco" na árvore está definida sem esconder o status? [Completude, Spec §FR-025, US3-6] {auto}

## Acessibilidade e consistência visual

- [x] CHK021 - Os requisitos de navegação por teclado e foco (árvore, diálogos de modo e de confirmação, ações de "Processar") estão definidos? [Gap] — busca por "teclado", "foco", "VoiceOver", "acessib", "contraste" na spec, no plan e no research: sem ocorrência (o `desktop-shell` também não os tem). Destino: `/create-tasks` (definir/especificar). {auto} — Resolvido na spec: FR-041 (execute-task FASE 1, 2026-11-26).
- [x] CHK022 - O nível de acessibilidade esperado (leitor de tela, contraste mínimo) foi decidido pelo dono do produto? [Gap, Assumption] — hoje a única regra é "marca que não dependa só de cor" (FR-023). {humano} — RESPONDIDO pelo operador (block-004 / dec-044, 2026-11-27): manter o nível atual (teclado, foco, status sem depender só de cor); leitor de tela e contraste fora do escopo (FR-050); sem código.
- [x] CHK023 - Está explícito que as telas novas seguem o tema (claro/escuro/sistema) e o tamanho de texto do `desktop-shell`? [Assumption, Gap] — o `desktop-shell` define o tema para "a janela inteira" (FR-021 dele), mas a spec desta feature não declara que as novas telas o herdam. {auto} — Resolvido na spec: FR-040 (execute-task FASE 1, 2026-11-26).
- [x] CHK024 - Todo texto visível está exigido em português do Brasil e a sintaxe em inglês, com forma de verificação? [Consistência, Spec §FR-031, SC-008] {auto}
- [x] CHK025 - Toda mensagem de erro exigida diz o que aconteceu e o que a pessoa pode fazer? [Clareza, Spec §FR-006, Contracts/project-api-usage.md §"Códigos de erro e como a interface os apresenta"] {auto}
- [x] CHK026 - O aviso de imagem relativa indisponível e a inatividade de links no Markdown de resultado estão definidos? [Completude, Spec §FR-029, US4-5, US4-6] {auto}
- [x] CHK027 - A profundidade de acabamento visual esperada (ex.: animações, densidade da árvore com milhares de nós) é adequada ao apetite do produto? [Risco, Spec §SC-003, FR-026] {humano} — RESPONDIDO pelo operador (block-004 / dec-045, 2026-11-27): manter o acabamento como está (FR-051); o operador ainda não viu as telas na janela real e pode reabrir; sem código.

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`/`[Ambiguity]`).
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto.
- Gaps abertos: CHK002, CHK003, CHK009 (Ambiguity), CHK014, CHK016 (Ambiguity), CHK021, CHK023 — destino conforme a skill: `[Gap]` → `/create-tasks`; `[Ambiguity]` → `/clarify`.
