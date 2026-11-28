# UX Checklist: Área de processamento no app desktop (desktop-processing)

**Purpose**: qualidade dos requisitos de interface do monitor, histórico, ações e exportação, incluindo acessibilidade
**Created**: 2026-11-28
**Feature**: [spec.md](../spec.md)

## Ponto de entrada e navegação

- [x] CHK001 - O ponto de entrada da área (aba no detalhe do projeto, sem item na barra lateral) está definido? [Completude, Spec §Clarifications; §FR-005; research Decision 15] {auto}
- [x] CHK002 - A volta do histórico para o visualizador ("Abrir Markdown") está definida sem tela nova? [Completude, Spec §FR-018; research Decision 15] {auto}
- [x] CHK003 - O comportamento ao trocar de projeto ou sair da aba durante uma consulta está definido (nada de um aparece no outro)? [Edge Case, Spec §FR-009; §Edge Cases "Troca rápida"] {auto}

## Estados e mensagens

- [x] CHK004 - Os estados vazios (sem job ativo, documento sem jobs, job sem tentativas) têm texto definido? [Completude, Spec §FR-019; US1 cenário 11; US3 cenários 8-9] {auto}
- [x] CHK005 - Os avisos de fluxo interrompido, projeto inexistente e processamento parado têm texto e condição de remoção definidos? [Clareza, Spec §FR-008, §FR-011] {auto}
- [x] CHK006 - A nota de qualidade está especificada sem conversão de escala e com o rótulo vindo de `accepted`? [Clareza, Spec §FR-016; US3 cenário 5] {auto}
- [x] CHK007 - O formato de exibição de datas (fuso, formato pt-BR) e da duração em segundos (casas decimais) está definido? [Resolvido em research Decision 17; antes Gap, Spec §FR-014, §FR-015 dizem "data" e "duração em segundos" sem formato] {auto}
- [x] CHK008 - "Nota exatamente como recebida" é compatível com a exibição "87,5" (vírgula decimal) do exemplo? [Resolvido em research Decision 17; antes Ambiguity, Spec §FR-016 vs US3 cenário 5; quickstart Cenário 4] {auto}

## Ações

- [x] CHK009 - A disponibilidade de cada ação por status do documento e por projeto arquivado está tabelada sem sobreposição com o "Processar" herdado? [Consistência, Spec §FR-012, §FR-020..FR-024; plan §Regras de comportamento] {auto}
- [x] CHK010 - O bloqueio de clique duplo (ação desabilitada até a resposta) está definido para todas as ações que escrevem? [Cobertura, Spec §FR-012, §FR-022, §FR-028] {auto}
- [x] CHK011 - Faz sentido "Cancelar" e "Reprocessar" pedirem confirmação e "Tentar de novo" não? [Consistência, Spec §FR-012 (com confirmação), US4 cenário 2 (confirma), US4 cenário 1 (sem confirmação)] {humano}
  - Decisão do operador (2026-11-28, repassada pela coordenadora; dec-043): fica como está. "Cancelar" e "Reprocessar" pedem confirmação e "Tentar de novo" não, porque tentar de novo não destrói nada.
- [x] CHK012 - O número máximo de cliques das tarefas principais está quantificado? [Mensurabilidade, Spec §SC-003, §SC-004, §SC-005, §SC-006] {auto}

## Volume e responsividade

- [x] CHK013 - "Permanecer responsiva" está quantificada para eventos ao vivo? [Mensurabilidade, Spec §SC-001 (≤ 2 s com ≥ 5 jobs); plan §Regras (lotes por quadro de animação)] {auto}
- [x] CHK014 - A paginação do histórico e da lista de ativos está definida? [Completude, Spec §FR-014; plan §Limites (100 por página; 50 linhas no monitor)] {auto}
- [x] CHK015 - O resumo "finalizados nesta sessão" tem limite de tamanho ou paginação quando milhares de jobs terminam numa sessão? [Resolvido em research Decision 17; antes Gap, Spec §US1 cenário 3, §FR-033; research Decision 10 só diz "lista em memória até trocar de projeto"] {auto}

## Acessibilidade

- [x] CHK016 - Todo status tem rótulo e marca que não dependem só de cor? [Completude, Spec §FR-031, §SC-009] {auto}
- [x] CHK017 - As abas e ações são operáveis por teclado com foco visível? [Completude, Spec §FR-031; plan §Arquivos herdados (barra de abas acessível por teclado)] {auto}
- [x] CHK018 - O destino do foco ao fechar diálogos (confirmação, escolha de motor) e após uma ação que remove a linha do monitor está definido? [Resolvido em research Decision 17; antes Gap, Spec §FR-031 não define gestão de foco] {auto}
- [x] CHK019 - O anúncio das mudanças de status ao vivo para leitor de tela (região viva) está no escopo? [Gap, Spec §SC-009 cobre cor e teclado, não leitor de tela] {humano}
  - Decisão do operador (2026-11-28, repassada pela coordenadora; dec-044): FORA do escopo desta feature. Pendência registrada: o anúncio de status ao vivo para leitor de tela não foi implementado e fica para trabalho futuro.

## Notes

- Items `{auto}` resolvidos com a evidência citada ou marcados `[Gap]`/`[Ambiguity]`; items `{humano}` decididos pelo operador em 2026-11-28, com a decisão anotada em cada item.
- Destino: `[Gap]` → tarefa "definir/especificar" no create-tasks; `[Ambiguity]` → decidir na implementação com a regra da spec (nota como recebida).
