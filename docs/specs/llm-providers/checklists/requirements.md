# Requirements Checklist: Camada única de LLM do assistente (llm-providers)

**Purpose**: Validar a qualidade geral dos requisitos (completude, clareza, consistência, mensurabilidade, cenários) da spec, do plan e dos contratos.
**Created**: 2026-12-02
**Feature**: [spec.md](../spec.md)

## Completude e rastreabilidade

- [x] CHK001 - Todo FR (FR-001 a FR-029) tem ao menos um cenário de aceite que o cobra? [Completude, Spec §User Scenarios; gate requirement-coverage.sh: requirements=29 covered=29 errors=0] {auto}
- [x] CHK002 - Todo FR tem destino de implementação identificado no plan? [Completude, Plan "Cobertura de requisitos" cobre FR-001 a FR-029 em 17 linhas] {auto}
- [x] CHK003 - A fronteira entre esta feature, `chat-engine` e `desktop-chat` está explícita para chave, aviso, tela e custo? [Completude, Spec "Fronteira de escopo"; FR-021] {auto}
- [x] CHK004 - Os pontos em aberto da spec estão todos resolvidos ou com dono? [Completude, Spec "Pontos em aberto" (block-001, block-002, dec-009)] {auto}
- [x] CHK005 - Cada dado factual externo (endereço, versão de API, id de modelo, preço, licença, endereço de host por runtime) aponta fonte oficial datada? [Completude, Plan Summary e Constitution Check V; research "Fontes" S1..S12] {auto}
- [x] CHK006 - Os quatro itens `[a confirmar]` da research (usage/service_tier, capability de ferramentas do Ollama, nome `Ollama.app`, sinal de contexto excedido) têm tarefa de releitura planejada antes do código que depende deles? [Gap, Plan "Riscos e mitigação"; research D4/D8/D9/D2] {auto} [fechado pelas tarefas 1.1 a 1.4: D4, D8 e D2 confirmados em 2026-12-02; D9 sem instalação para observar, regra segura mantida]

## Clareza e mensurabilidade

- [x] CHK007 - "Streaming sem acúmulo" é mensurável? [Clareza, Spec SC-003: primeiro pedaço antes do último emitido em 100% dos casos; concatenação igual ao modo sem streaming] {auto}
- [x] CHK008 - O limite de tempo de FR-009 tem valor padrão definido? [Clareza, Spec FR-009 delega ao plan; research D11: `ARTIGO2MD_LLM_CONNECT_TIMEOUT_S=10` e `ARTIGO2MD_LLM_READ_TIMEOUT_S=60`] {auto}
- [x] CHK009 - "Sufixo curto de identificação" da chave está quantificado? [Clareza, Spec FR-004; Contracts assistant-http `PUT /credential`: "4 últimos"] {auto}
- [x] CHK010 - O diagnóstico do Ollama tem critério de tempo mensurável? [Mensurabilidade, Spec SC-006: até 5 s; Plan Performance Goals: sonda do container até 4 s] {auto}
- [x] CHK011 - O critério de "custo correto" é verificável de forma independente? [Mensurabilidade, Spec SC-004: recálculo independente por categoria de token em 100% dos casos] {auto}
- [x] CHK012 - SC-007 (4 de 5 usuários chegam a "pronto" só com o guia) tem protocolo de teste e responsável definidos, já que a validação fica fora desta feature? [Ambiguity, Spec SC-007 "validado na desktop-chat ou em teste de usabilidade, com o operador"] {humano} **Decidido pelo operador em 2026-12-03:** o teste de usabilidade de SC-007 é feito na `desktop-chat`, com o fluxo completo do chat, com o operador como responsável e 5 pessoas reais; o protocolo entra na spec da `desktop-chat`.
- [x] CHK013 - Os termos "completo", "parcial" e "ausente" do uso de tokens têm definição única? [Clareza, Spec FR-017 e Key Entities "Uso de tokens"; Data-model] {auto}

## Consistência

- [x] CHK014 - Onde mora a chave é consistente entre FR-003, FR-004, FR-028, User Story 2 e Key Entities? [Consistência, Spec FR-003/FR-028 (Keychain no app, memória na API)] {auto}
- [x] CHK015 - O aceite do aviso é descrito com o mesmo escopo (único por instalação, só Exceção A) em FR-006, Clarifications e Pontos em aberto? [Consistência, Spec FR-006; Clarifications dec-009] {auto}
- [x] CHK016 - Os cinco estados do diagnóstico do Ollama de FR-019 aparecem coerentes em US6, SC-006, Key Entities e Edge Cases? [Consistência, Spec FR-019; US6 cenários 1-4 e 8; Edge Cases "porta diferente"] {auto}
- [x] CHK017 - O teto padrão de `max_tokens` é coerente entre plan (SEC-04) e contrato da interface? [Consistência, Plan SEC-04: padrão 4 096, teto 16 384; Contracts llm-interface "Tetos": teto 16 384] {auto}
- [x] CHK018 - Os motivos de indisponibilidade de FR-023 (chave, chave não entregue, aviso, Ollama pronto, runtime sem alcance) mapeiam para códigos no modelo de dados? [Consistência, Data-model Availability `missing`; `key_missing` cobre chave ausente e não entregue] {auto}
- [x] CHK019 - FR-023 lista "chave" e "chave não entregue à API" como motivos distintos, mas o campo `missing` do data-model só tem `credential_not_delivered` (a API não distingue as duas situações). Isso é intencional e está dito? [Ambiguity, Spec FR-023 vs Data-model Availability `missing`] {auto} [fechado pela tarefa 1.5]

## Cenários e edge cases

- [x] CHK020 - Os fluxos de falha de rede, limite de taxa, contexto excedido e erro de provedor têm tipo de erro e mensagem definidos? [Cobertura, Spec Edge Cases e FR-009; Data-model tabela de erros] {auto}
- [x] CHK021 - A troca ou remoção da chave durante uma geração tem comportamento definido? [Cobertura, Spec "Decisões de infraestrutura"; research D6: cada geração usa `snapshot()` imutável] {auto}
- [x] CHK022 - Gerações simultâneas têm isolamento definido de fluxo, cancelamento e custo? [Cobertura, Spec FR-007 e Edge Cases; Contracts llm-interface regra 7] {auto}
- [x] CHK023 - Os cenários de recusa (sem aviso, sem chave, aviso de versão antiga, registro corrompido) estão cobertos? [Cobertura, Spec US1-2/3/5, Edge Cases "armazenamento do aceite corrompido"] {auto}
- [x] CHK024 - O comportamento com API reiniciada depois da entrega da chave está definido? [Cobertura, Spec US2-6, Edge Cases, FR-028 "Consequência aceita"] {auto}

## Dependências e premissas

- [x] CHK025 - A premissa de que o Ollama é opcional e nunca dependência da stack está explícita? [Premissa, Spec FR-027; Plan Constitution Check II] {auto}
- [x] CHK026 - A restrição "só dois destinos de rede" está tratada como requisito e como teste? [Dependência, Spec FR-011; Plan SEC-02 "teste que falha se outro host for chamado"; Quickstart cenário 9] {auto}
- [x] CHK027 - Os contratos `llm-interface`, `assistant-http` e `desktop-assistant` estão marcados como PROPOSTA; quem valida e quando (antes do create-tasks ou durante o execute-task)? [Assumption, Contracts: "[PROPOSTA — a validar na implementação]"] {humano} **Decidido pelo operador em 2026-12-03:** os contratos `llm-interface`, `assistant-http` e `desktop-assistant` valem como implementados e testados nesta feature. Mudanças necessárias entram pela spec da feature consumidora (`chat-engine`, `desktop-chat`).
- [x] CHK028 - O texto final do aviso é aprovado na `desktop-chat`; há requisito de que o conteúdo mínimo desta feature (o que sai e o que não sai) seja suficiente para essa aprovação sem retrabalho do mecanismo de versão? [Assumption, Spec FR-006; Contracts assistant-http `GET /notice`] {humano} **Decidido pelo operador em 2026-12-03:** o conteúdo mínimo do aviso basta. O texto final é aprovado na `desktop-chat`; se mudar, só sobe `NOTICE_VERSION` e o usuário aceita de novo, sem mudar o mecanismo.

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`)
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto
- CHK006 e CHK019 permanecem `[ ]` por serem gaps: CHK006 vira tarefa de releitura no `create-tasks`; CHK019 vira esclarecimento de texto (spec ou data-model) no `create-tasks`
