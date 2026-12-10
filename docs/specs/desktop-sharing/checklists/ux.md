# UX Checklist: Compartilhamento externo no app desktop (desktop-sharing)

**Purpose**: validar a qualidade dos requisitos de interação, estados, avisos e acessibilidade da área "Compartilhamento" (não testa implementação).
**Created**: 2026-12-09
**Feature**: [spec.md](../spec.md)

## Estados e feedback

- [x] CHK001 - Os quatro estados do túnel (desligado, ligando, ligado, com problema) e o horário da última verificação estão definidos em texto? [Completude, Spec §FR-001] {auto}
- [x] CHK002 - O requisito evita afirmar "acessível pela internet", limitando o texto de "ligado" ao que o runtime reporta? [Clareza, Spec §Lacunas "Conectividade real"; Plan research D2 "Túnel ligado (contêiner em execução)"] {auto}
- [x] CHK003 - Operações longas têm requisito de não congelar a interface e de mostrar a etapa atual? [Completude, Spec §FR-034] {auto}
- [x] CHK004 - O comportamento com infraestrutura parada ou API fora do ar (motivo em português, atalho ao painel de infraestrutura, demais telas utilizáveis) está definido? [Cobertura, Spec §FR-004, §FR-037, §Edge Cases] {auto}
- [x] CHK005 - Os estados de token (ativo, expirado, revogado) e o motivo de bloqueio têm texto equivalente à cor e explicação de reabilitação? [Completude, Spec §FR-021, §FR-023, US1-6] {auto}
- [x] CHK006 - Estão definidos os estados vazios (nenhum token emitido, registro de acessos vazio, nenhuma conversa externa, nenhum projeto ativo para escolher na emissão)? [Resolvido na FASE 1 (tarefas 1.2.1 e 1.2.2): Spec §FR-041, §US1-8, §US1-9, §US4-6, Edge Cases; quickstart cenário 11] {auto}
- [x] CHK007 - A expiração de um token com o app aberto e o projeto de escopo arquivado/excluído têm comportamento de exibição definido? [Cobertura de Edge Cases, Spec §Edge Cases] {auto}
- [x] CHK008 - O aviso de assistente indisponível (clientes externos serão recusados) e o atalho às configurações do assistente estão especificados? [Completude, Spec §FR-012] {auto}

## Avisos e confirmações

- [x] CHK009 - O aviso do operador do túnel tem conteúdo mínimo enumerado (i a iii), é exibido a cada vez e não oferece "não mostrar de novo"? [Clareza, Spec §FR-002, §Clarifications] {auto}
- [x] CHK010 - Os quatro avisos obrigatórios do roadmap têm destino explícito: (a) e (d) em FR-002, (b) IP nos registros em FR-027, (c) devolução de orçamento em FR-030? [Rastreabilidade, Spec §FR-002, §FR-027, §FR-030] {auto}
- [x] CHK011 - O aviso antes de fechar a janela do valor do token sem ter copiado está especificado? [Completude, Spec §FR-020, §Edge Cases] {auto}
- [x] CHK012 - Há lembrete resumido do aviso de privacidade sempre que o estado "ligado" é exibido? [Completude, Spec §FR-011, US2-5] {auto}
- [x] CHK013 - A confirmação do corte diz que a revogação não se desfaz e não exige mais que uma confirmação? [Clareza, Spec §FR-014] {auto}

## Fluxos e interação

- [x] CHK014 - "No máximo dois passos de interação" está definido (o que conta como passo; a confirmação entra na conta)? [Resolvido na tarefa 1.5.1: Spec §FR-014 (definição de passo; a confirmação entra na conta), §US3-5; research Decision 14, item 2] {auto}
- [x] CHK015 - Há requisito de acesso ao corte a partir de qualquer tela quando o túnel está desligado mas há tokens ativos, dado que o indicador de FR-007 só existe com o túnel ligado e FR-014 remete a FR-007? [Resolvido na tarefa 1.5.2: Spec §FR-014 (a)/(b), §FR-007, §US3-5/6; research Decision 14, item 2 (opção A escolhida; opção B, indicador com túnel desligado, exigiria consulta nova da API pela barra de status e fica como mudança de requisito do dono do produto)] {auto}
- [x] CHK016 - A política de saída (pergunta a cada vez, "Desligar e sair" como padrão e foco inicial, preferência guardada, falha com comando manual, escopo do encerramento forçado) está completa e sem lacuna entre as opções? [Completude, Spec §FR-013 (a-e), US2-8, US2-9] {auto}
- [x] CHK017 - O que acontece ao fechar um diálogo sem escolher (Esc, clique fora, botão de fechar) está definido para o diálogo de saída, o de corte e o de confirmação de apagar registro? [Resolvido na tarefa 1.2.3: Spec §FR-042, §US3-7, §US4-7; data-model `ExitChoice`; contracts `sharing_exit_decide`; quickstart cenário 5 passo 8 e cenário 11 passo 2] {auto}
- [x] CHK018 - O formulário de emissão define campos obrigatórios, ausência de valores pré-preenchidos para validade e teto, validação prévia e formulário mantido após recusa? [Clareza, Spec §FR-018, US1-3] {auto}
- [x] CHK019 - O formato de entrada de validade (data, hora, fuso) e de teto (separador decimal em pt-BR, casas) está definido, em vista de FR-023 exigir decimais "exatamente como recebidos"? [Resolvido na tarefa 1.5.3: Spec §FR-018 (entrada), §FR-023 ("exatamente como recebidos" vale para a exibição); data-model `IssueTokenInput`; quickstart cenário 11 passo 3] {auto}
- [x] CHK020 - "Rola ou pagina a lista" (US1-7) define um único mecanismo de navegação de páginas para tokens e registros? [Resolvido na tarefa 1.5.4: Spec §FR-044 ("Carregar mais"), §US1-7, §US4-5, §FR-021, §FR-025; quickstart cenário 11 passo 4] {auto}
- [x] CHK021 - O filtro por origem da lista do assistente cobre todas as conversas ou só as já carregadas (o filtro é feito no cliente sobre páginas carregadas)? [Resolvido na tarefa 1.5.5: Spec §FR-029 (todas as conversas, com carregamento das páginas restantes), §US5-2; research Decision 11 e Decision 14, item 5; quickstart cenário 11 passo 6] {auto}
- [x] CHK022 - A conversa externa de token revogado ou de rótulo não resolvido continua marcada sem rótulo inventado? [Cobertura, Spec §US5-4, §FR-028] {auto}
- [x] CHK023 - Texto livre vindo do servidor ou do usuário (rótulo, rota, origem, endereço informado) tem requisito de exibição como texto puro? [Completude, Spec §FR-024, §Edge Cases] {auto}
- [x] CHK024 - Resultado, método ou canal desconhecidos do app têm requisito de exibição do valor original? [Cobertura de Edge Cases, Spec §FR-025, SC-009] {auto}

## Acessibilidade, idioma e métricas

- [x] CHK025 - Há requisito de operação integral pelo teclado, rótulos acessíveis, região de anúncio, foco visível e estado nunca só por cor? [Completude, Spec §FR-036, §FR-007, SC-007] {auto}
- [x] CHK026 - O critério de contraste está quantificado com fonte oficial (hoje "limiares só com fonte consultada; sem ela, PROPOSTA")? [Resolvido pelo dono do produto: segue os tokens de cor e contraste já usados no restante do app, sem limiar numérico próprio (block-002, item 1, dec-032, 2026-12-10); Spec §FR-036, §Clarifications] {humano}
- [x] CHK027 - Todo texto visível é exigido em português do Brasil, com nomes técnicos fora da mensagem principal? [Completude, Spec §FR-035, SC-007] {auto}
- [x] CHK028 - A localização da área (entrada própria da faixa de ícones, abas, painéis, barra de status) segue a disposição preferida do app? [Consistência, Spec §FR-036; memória do projeto "Disposição estilo JetBrains"] {auto}
- [x] CHK029 - O guia de configuração do túnel exige português, ausência de internet, endereços copiáveis e nenhuma abertura de navegador? [Completude, Spec §FR-010] {auto}
- [x] CHK030 - A meta de "2 minutos para emitir e copiar o token" e a de 10 s do corte são adequadas ao produto (hoje PROPOSTA)? [Resolvido pelo dono do produto: metas confirmadas, marca PROPOSTA removida (block-002, item 2, dec-032, 2026-12-10); Spec §SC-001, §SC-003] {humano}

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`/`[Ambiguity]`/`[Conflict]`/`[Assumption]`)
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto
- Destino dos gaps: `[Ambiguity]`/`[Conflict]` para `/clarify`; `[Gap]` para `/create-tasks` (tarefa "definir/especificar X"); `{humano}` antes de `/execute-task`
