# Security Checklist: Camada única de LLM do assistente (llm-providers)

**Purpose**: Validar a qualidade dos requisitos de segurança e privacidade (Exceção A da constitution 2.0.0, chave do usuário, destinos de rede, logs).
**Created**: 2026-12-02
**Feature**: [spec.md](../spec.md)

## Chave do usuário

- [x] CHK049 - Todos os locais proibidos para a chave (repositório, banco, configuração, ambiente persistido, log, erro) estão enumerados e são testáveis? [Completude, Spec FR-003; SC-002 busca literal com zero ocorrências] {auto}
- [x] CHK050 - O comportamento sem Keychain disponível proíbe fallback em texto claro? [Edge case, Spec FR-003 e Edge Cases (último item)] {auto}
- [x] CHK051 - O canal de entrega da chave à API proíbe argumento de linha de comando, ambiente persistido e arquivo? [Completude, Spec FR-028] {auto}
- [x] CHK052 - A origem aceita para a entrega está restrita e há controle de autenticação do chamador? [Completude, Spec FR-028 (loopback); Contracts assistant-http: token do app + recusa de `Origin`] {auto}
- [x] CHK053 - A consulta da chave nunca devolve o valor completo, e o requisito define o que é visível (presença e sufixo)? [Clareza, Spec FR-004] {auto}
- [x] CHK054 - O requisito de mascaramento cobre mensagens de erro do provedor que ecoam a chave? [Cobertura, Spec FR-012 e Edge Cases "erro traz a chave"; Plan SEC-05] {auto}
- [x] CHK055 - O risco do token do app em variável de ambiente do container está tratado? [Risco, Plan SEC-01 (comparação de sufixo, aceite e provedor só pelo app)] {auto}

## Exceção A e destinos de rede

- [x] CHK056 - O que pode sair da máquina (pergunta, histórico, trechos) e o que não pode (arquivo, Markdown completo) está especificado? [Completude, Spec FR-006 e FR-011] {auto}
- [x] CHK057 - Os destinos externos permitidos são uma lista fechada, sem endereço configurável? [Clareza, Spec FR-011; Plan Constraints (destinos fixos); Contracts llm-interface "Fábrica"] {auto}
- [x] CHK058 - Proxy de ambiente, `.netrc` e redirecionamento estão excluídos do cliente HTTP? [Cobertura, Plan SEC-02] {auto}
- [x] CHK059 - Há teto de tamanho do pedido para impedir envio de documento inteiro disfarçado de trechos? [Cobertura, Plan SEC-04] {auto}
- [x] CHK060 - O requisito de zero telemetria está explícito e a escolha de dependência o respeita? [Completude, Spec FR-011; Plan Constitution Check I (SDK com `opentelemetry-api` descartado)] {auto}
- [x] CHK061 - O Ollama nunca é orientado a escutar fora do loopback, nem pelo guia? [Completude, Spec FR-022 e FR-029; US6-8] {auto}

## Logs, ferramentas e injeção

- [x] CHK062 - O log padrão exclui conteúdo de mensagens, respostas e argumentos de ferramentas, com modo de diagnóstico explícito? [Completude, Spec FR-012; Plan SEC-05/SEC-07] {auto}
- [x] CHK063 - Há tetos de leitura que evitam esgotamento de memória por resposta sem fim? [Cobertura, Plan SEC-03 (1 MiB por linha, 16 MiB por resposta)] {auto}
- [x] CHK064 - A camada declara que não executa ferramentas e a responsabilidade sobre injeção indireta tem dono? [Clareza, Spec FR-010; Plan SEC-06 (obrigação da `chat-engine`)] {auto}
- [x] CHK065 - O estado "aviso ilegível" falha de modo seguro? [Edge case, Spec FR-006 e Edge Cases] {auto}
- [x] CHK066 - A obrigação da `chat-engine` listada em SEC-06 (validar argumentos contra o schema, limitar rodadas, tratar trechos como não confiáveis) está registrada em artefato da própria `chat-engine` ou no roadmap, e não só neste plan? [Gap, Plan SEC-06; Spec "Fica para a chat-engine"] {auto} [fechado pela tarefa 1.6]
- [x] CHK067 - O apetite de risco residual aceito (atacante local com execução como o usuário; sufixo da chave comparável) foi aprovado pelo dono do produto? [Assumption, Plan SEC-01 "Limite documentado"] {humano} **Decidido pelo operador em 2026-12-03:** risco residual aceito. Quem executa código como o usuário já tem acesso maior que os 4 caracteres finais da chave, que servem só para identificar qual chave está configurada.

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`)
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto
- CHK066 vira tarefa de registro da obrigação no roadmap/backlog da `chat-engine` (follow-up em `create-tasks`)
