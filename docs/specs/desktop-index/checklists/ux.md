# UX Checklist: Índice do acervo no app desktop (desktop-index)

**Purpose**: Validar a qualidade dos requisitos de interação, estados, mensagens e acessibilidade das telas novas (painel de infraestrutura, etapa de modelos, seção "Índice" do projeto).
**Created**: 2026-12-10
**Feature**: [spec.md](../spec.md)

## Estados e feedback

- [x] CHK001 - Os estados visíveis do worker de embeddings estão enumerados e nomeados em português? [Completude, Spec §FR-001: parado, iniciando, em execução, parado de forma inesperada] {auto}
- [x] CHK002 - O requisito de "parado de forma inesperada" define motivo, ausência de reinício automático e a ação oferecida? [Clareza, Spec §FR-004: motivo traduzido do código de saída, sem laço, "Reiniciar"] {auto}
- [x] CHK003 - O comportamento de progresso do download dos modelos é restrito ao que o processo informa, com proibição explícita de valores inventados? [Clareza, Spec §FR-012, SC-009] {auto}
- [x] CHK004 - Os requisitos de honestidade do status (índice vazio, em andamento, não aptos, divisão por zero) são específicos e mensuráveis? [Clareza, Spec §FR-017, SC-001] {auto}
- [x] CHK005 - O comportamento da tela quando a consulta periódica falha está definido (último valor conhecido não apresentado como atual)? [Cobertura de Edge Cases, Spec §FR-018, Edge Cases "API indisponível no meio do acompanhamento"] {auto}
- [x] CHK006 - "Atualiza sozinha" está quantificado com um limite de tempo? [Mensurabilidade, Spec §FR-018, SC-003: 5 s, marcado `[PROPOSTA]`] {auto}
- [ ] CHK007 - O limite de 5 s de atualização (meta `[PROPOSTA]`, sem intervalo de consulta fixado pela API) reflete o apetite do produto entre responsividade e carga na API local? [Assumption, Spec §FR-018] {humano}
- [x] CHK008 - "Quantidade finita de linhas" das últimas mensagens do worker está quantificada na spec? [Ambiguity, Spec §FR-005: sem número; o valor (200 linhas) só aparece em research.md Decision de buffer — decidir se a spec deve citá-lo] {auto} — Resolvido (tarefa 1.1): FR-005 diz "últimas 200 linhas", citando `MAX_LINES` em `pool.rs:32` como parâmetro de desenho.

## Fluxos de confirmação e ações

- [x] CHK009 - A confirmação do download de modelos define o conteúdo mínimo do diálogo (internet só nesta etapa, tamanho aproximado, local dos arquivos)? [Completude, Spec §FR-010, US3 cenário 2] {auto}
- [x] CHK010 - A origem do tamanho aproximado exibido está definida (derivado do registro, nunca digitado)? [Clareza, Spec §FR-010] {auto}
- [x] CHK011 - O diálogo "Indexar mesmo assim" tem condição de exibição, texto de orientação e efeito de recusa especificados? [Completude, Spec §FR-022, US4 cenário 7] {auto}
- [x] CHK012 - O diálogo de confirmação da carga completa define o que deve mostrar (resumo da amostra, estimativa rotulada, taxa e falhos em destaque) e o efeito de cancelar? [Completude, Spec §FR-026, FR-028, US5 cenários 1, 2, 5] {auto}
- [x] CHK013 - Está definido qual é a ação principal da seção em cada fase do índice e quando cada ação fica desabilitada, com explicação? [Completude, Spec §FR-027, US4 cenário 6, US6 cenário 6] {auto}
- [x] CHK014 - O requisito de desabilitação em projeto arquivado cobre todas as ações (indexar, tentar de novo, configuração) e exige explicação? [Completude, Spec §FR-020, US1 cenário 7] {auto}
- [x] CHK015 - Os requisitos de seleção de documentos para nova tentativa definem o limite e a mensagem de recusa? [Clareza, Spec §FR-029, US6 cenário 3: até 100, orientação para "todos"] {auto}
- [x] CHK016 - A estimativa da carga completa é exigida como "estimativa" e nunca como garantia, usando o rótulo da API? [Clareza, Spec §FR-025, US4 cenário 3] {auto}
- [x] CHK017 - O comportamento de reversão da opção de indexação automática em caso de erro está especificado? [Cobertura, Spec §FR-030, US7 cenário 4] {auto}
- [x] CHK018 - O requisito de lista de documentos define filtros, paginação e campos por estado? [Completude, Spec §FR-019, Edge Cases "milhares de documentos"] {auto}
- [x] CHK019 - O efeito do worker de embeddings parado sobre o indicador resumido da barra lateral está especificado? [Consistência, Spec §FR-001, US2 cenário 12] {auto}
- [x] CHK020 - A meta SC-002 (até 3 ações do worker parado à amostra em andamento) é mensurável e consistente com o fluxo das stories 2 e 4? [Mensurabilidade, Spec §SC-002, US2, US4] {auto}

## Idioma e acessibilidade

- [x] CHK021 - O requisito de idioma cobre mensagens traduzidas de códigos de saída e de estados da API, e é verificável? [Clareza, Spec §FR-033, SC-008, US8 cenário 2] {auto}
- [x] CHK022 - Os requisitos de acessibilidade definem rótulo em português, operação só por teclado e não depender só de cor? [Completude, Spec §FR-035, US8 cenário 6] {auto}
- [x] CHK023 - O critério de verificação de acessibilidade é mensurável (100% dos controles e estados anunciados, VoiceOver)? [Mensurabilidade, Spec §SC-011] {auto}
- [x] CHK024 - Os requisitos de acessibilidade especificam o anúncio de mudanças dinâmicas (progresso atualizado por consulta periódica, estado do worker) para leitor de tela, e não só rótulos estáticos? [Gap, Spec §FR-035: cita "controles, estados e contagens" mas não regiões ao vivo/atualizações] {auto} — Resolvido (tarefa 1.2): FR-035 enumera as mudanças dinâmicas e a política `[PROPOSTA]` de regiões ao vivo (spec FR-035, US8-6, SC-011; research Decision 10).
- [ ] CHK025 - A profundidade de acessibilidade exigida (verificação manual com VoiceOver apenas, sem critério automatizado) é adequada ao apetite de qualidade do produto? [Assumption, Spec §SC-011] {humano}

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`/`[Ambiguity]`)
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto
- CHK008 e CHK024 sao gaps de requisito: destino `/create-tasks` (definir/especificar) conforme a skill
