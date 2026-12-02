# Requisitos/Veracidade Checklist: page-provenance

**Purpose**: Validar completude, clareza e mensurabilidade dos requisitos de procedência de página e do Princípio V (nunca inventar página).
**Created**: 2026-12-02
**Feature**: [spec.md](../spec.md) · plano: [plan.md](../plan.md)

## Veracidade (Princípio V)

- [x] CHK018 - A regra "página desconhecida nunca é inventada" é um requisito testável (MUST NOT interpolar/preencher) e vale para marcadores e mapa? [Mensurabilidade, Spec §FR-003, SC-001 ("páginas inventadas é zero")] {auto}
- [x] CHK019 - O critério de evidência para a reserva (correspondência com o texto da página; ambiguidade ⇒ desconhecido) está definido? [Clareza, Spec §FR-005, Edge Cases "Texto repetido em várias páginas"] {auto}
- [x] CHK020 - O conflito entre "um marcador por página" (FR-001/SC-002) e "nunca inventar" está resolvido de forma rastreável? [Consistência, Spec Clarifications (ajuste pós-plan), research Decision 7, data-model `unlocated_pages`] {auto}
- [x] CHK021 - A procedência de cada entrada (motor, reserva, desconhecida) é obrigatória e enumerada? [Completude, Spec §FR-006, data-model `source`] {auto}
- [x] CHK022 - O comportamento de cada motor sobre páginas está ancorado em fonte rastreável ou explicitamente marcado como não verificado? [Completude, Spec §FR-004, research Decisions 1-4, plan.md "Riscos" 2, 3 e 6] {auto}
- [x] CHK023 - A informação de página que contradiz o PDF (fora de `1..total`) tem requisito de descarte com aviso em português? [Cobertura de edge case, Spec §FR-003, FR-014, FR-015, US2 cenário 4] {auto}

## Qualidade, compatibilidade e escopo

- [x] CHK024 - A não-interferência na avaliação de qualidade e no roteador é objetiva (mesmas métricas com e sem a feature) e o fluxo do plano a garante (avaliação sobre Markdown sem marcadores)? [Mensurabilidade, Spec §FR-007, SC-003, plan.md "Fluxo (worker e CLI)"] {auto}
- [x] CHK025 - A falha na produção do mapa não derruba o job, com critério mensurável (100% dos jobs concluem em falha simulada)? [Qualidade de critério, Spec §FR-013, SC-004] {auto}
- [x] CHK026 - O comportamento para resultados antigos e para reprocessamento (sem reprocesso em massa, job anterior intacto) está especificado? [Cobertura de cenário, Spec §FR-010, FR-011, US5, SC-006] {auto}
- [x] CHK027 - Os limites do worker (sem banco, sem rede externa) e da licença de dependências estão preservados como requisitos? [Consistência, Spec §FR-008, FR-017, plan.md "Constitution Check"] {auto}
- [x] CHK028 - Todo requisito funcional (FR-001..FR-017) tem ao menos um cenário de aceite associado? [Cobertura, `requirement-coverage.sh`: requirements=17, covered=17, errors=0] {auto}
- [x] CHK029 - Existe estratégia de teste sem Docker por requisito, com PDFs de página conhecida e Docling real só sob `ARTIGO2MD_SLOW=1`? [Completude, Spec §FR-017, plan.md "Testes (FR-017)"] {auto}
- [x] CHK030 - A convenção de numeração (a partir de 1) e a faixa de números válidos estão definidas? [Clareza, Spec Clarifications Q1, FR-001, data-model `pages`] {auto}

## Lacunas e pontos em aberto

- [x] CHK031 - SC-001 ("apontam para a página correta") define se um trecho ligado a um intervalo (`pages=A-B`, caso Docling) que contém a página correta conta como correto? [Ambiguity, Spec §SC-001, research Decision 1, plan.md "Riscos" 5] {auto} — resolvido (dec-024): SC-001 editado, intervalo com a página correta conta como acerto
- [x] CHK032 - SC-007 exige medição para os quatro motores; está definido o que vale para o MinerU, não instalado no ambiente de teste e sem medição? [Ambiguity, Spec §SC-007, research "Cobertura medida por motor" (MinerU "não medido"), Decision 4] {auto} — resolvido (dec-025): SC-007 editado, MinerU "não medido"
- [x] CHK033 - Os valores de cobertura do SC-007 vêm de sonda não reproduzível; o requisito de substituí-los por medição versionada está num artefato de tarefa? [Gap, research "Cobertura medida por motor", plan.md "Testes" (linha "medição SC-007")] {auto}
- [x] CHK034 - O comportamento do pymupdf4llm 2.0 (resolvido em Python 3.10 pelo `uv.lock`) tem requisito de verificação além do teste do caminho de reserva? [Gap, plan.md "Riscos" 6] {auto} — resolvido (tarefa 1.4): pymupdf4llm 2.0 é pacote vazio (sem código); sem motor em Python 3.10 (research Decision 3)
- [x] CHK035 - O uso de "trecho" no spec (US1, FR-002) e o "bloco/entrada" do data-model têm a mesma granularidade explicitada no próprio spec? [Ambiguity, Spec §FR-002, Key Entities "Entrada do mapa", data-model.md] {auto} — resolvido (dec-024): glossário no spec, trecho = entrada do mapa
- [ ] CHK036 - Marcadores sempre ativos na CLI e na web legada (visíveis como texto no Markdown cru) são aceitáveis para quem consome essas saídas? [Risco, Spec §FR-016, Clarifications (dec-010, score 2)] {humano}
- [ ] CHK037 - Documentos antigos só ganham mapa ao reprocessar (sem ação em massa) atende à expectativa de uso do acervo? [Assumption, Spec §FR-011, Clarifications Q3] {humano}

## Notes

- Itens `{auto}` resolvidos contra spec/plan/research; `[x]` só com citação.
- Gaps (CHK033, CHK034) e ambiguidades (CHK031, CHK032, CHK035): ver follow-up em `api.md` Notes; destino: `/create-tasks` (Gap) e decisão no plan/spec (Ambiguity).
- Itens `{humano}` (CHK036, CHK037) ficam abertos para o dono do produto.
