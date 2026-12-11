# Security Checklist: Índice do acervo no app desktop (desktop-index)

**Purpose**: Validar a qualidade dos requisitos de confinamento local, proteção de credenciais, entrada de dados e registros do app.
**Created**: 2026-12-10
**Feature**: [spec.md](../spec.md)

## Rede e confinamento

- [x] CHK001 - O requisito de rede restringe conexões a `127.0.0.1` e define a única exceção (processo de download confirmado)? [Clareza, Spec §FR-032, SC-004] {auto}
- [x] CHK002 - A proibição de telemetria e de verificação de atualização está explícita? [Completude, Spec §FR-032] {auto}
- [x] CHK003 - O download dos modelos exige confirmação explícita e proíbe disparo implícito (abrir o app, iniciar worker, pedir indexação)? [Completude, Spec §FR-014, US3 cenário 2] {auto}
- [x] CHK004 - O requisito do download define que a rede é acessada por processo próprio, nunca por conexão do app? [Clareza, Spec §FR-011] {auto}
- [x] CHK005 - A recusa de endereço de hub diferente do padrão e de modo offline está especificada sem contorno pelo app? [Cobertura, Spec §FR-011, US3 cenário 6] {auto}
- [x] CHK006 - Está proibida a instalação automática de dependências, com o comando apenas exibido como texto? [Clareza, Spec §FR-008, Fora de escopo] {auto}

## Credenciais e registros

- [x] CHK007 - A transmissão das credenciais da fila está restrita ao ambiente do processo (não tela, argumento ou registro)? [Clareza, Spec §FR-002, FR-036] {auto}
- [x] CHK008 - Os requisitos de ausência de credenciais cobrem tela, mensagens, registros e lista de processos, com critério mensurável? [Mensurabilidade, Spec §FR-036, SC-007, US8 cenário 4] {auto}
- [x] CHK009 - O conteúdo permitido no registro do app está delimitado (só códigos, estados e contagens; sem caminhos de documentos nem `message` bruta)? [Clareza, Spec §FR-036] {auto}
- [x] CHK010 - As mensagens do worker mostradas nos detalhes são exigidas sem credenciais? [Completude, Spec §FR-005] {auto}
- [x] CHK011 - A origem da credencial da fila está definida em algum artefato da feature, além da proibição de exibi-la? [Completude, Spec §FR-002 define só onde a credencial não pode aparecer; origem coberta em contracts/external-processes.md (credenciais lidas de `<repo>/stack/.env`) e research.md Decision do worker (env_file)] {auto}

## Entrada e execução

- [x] CHK012 - A proibição de interpretação por shell de valores controlados pelo usuário está declarada? [Clareza, Spec §FR-002] {auto}
- [x] CHK013 - A validação da pasta do repositório antes de cada operação (worker e download) está especificada, com recusa sem execução? [Cobertura, Spec §Edge Cases "Pasta do repositório movida ou apagada", FR-002] {auto}
- [x] CHK014 - O corpo da alteração de `auto_index` exige booleano literal conforme o contrato? [Consistência, Spec §Contratos consumidos (Indexação automática)] {auto}
- [x] CHK015 - Há limite explícito para entrada em lote (até 100 ids) e tratamento de seleção maior? [Cobertura, Spec §FR-029] {auto}
- [x] CHK016 - A decisão de carga completa exige confirmação do usuário e proíbe indexar fora da amostra antes dela, com métrica de verificação? [Mensurabilidade, Spec §FR-026, SC-006] {auto}
- [x] CHK017 - A integridade dos modelos (adulterados ou fora do registro) tem comportamento definido no app (modelos indisponíveis, descarte do registro, nova confirmação)? [Cobertura, Spec §FR-013, Edge Cases "Modelos apagados do cache"] {auto}
- [ ] CHK018 - A exposição de caminhos de documentos na própria tela (lista de documentos) versus o registro sem caminhos (FR-036) está justificada como decisão consciente de privacidade? [Assumption, Spec §FR-019 vs §FR-036] {humano}
- [ ] CHK019 - O fato de as rotas do índice não exigirem autenticação (conforme a fonte citada em research.md) está aceito como risco para o escopo local e monousuário? [Assumption, Spec §Decisões de infraestrutura (app local e monousuário); Plan research Decision sobre autenticação] {humano}

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`)
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto
- CHK011: a spec nao cita a origem da credencial; a cobertura esta em contracts/external-processes.md e research.md (sem gap bloqueante)
