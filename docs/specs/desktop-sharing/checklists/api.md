# API Checklist: Compartilhamento externo no app desktop (desktop-sharing)

**Purpose**: validar a qualidade dos requisitos de contrato: rotas consumidas da `chat-gateway`, comandos Tauri novos, processos externos (Compose) e tratamento de erros (não testa implementação).
**Created**: 2026-12-09
**Feature**: [spec.md](../spec.md) | [tauri-commands](../contracts/tauri-commands.md) | [external-processes](../contracts/external-processes.md)

## Rotas e contratos consumidos

- [x] CHK001 - Cada operação de gestão (emitir, listar, revogar, registros, apagar registros) mapeia para uma rota do contrato publicado, com a fonte citada? [Rastreabilidade, Spec §Contratos que esta feature consome; contracts/tauri-commands.md tabela "Tokens e registros"] {auto}
- [x] CHK002 - A revogação de todos os tokens (`revoke-all`) está mapeada ao corte, com contagens vindas só da resposta da API? [Completude, Spec §FR-014, §FR-015; contracts/tauri-commands.md `sharing_cut_all`] {auto}
- [x] CHK003 - O app é restrito às rotas de gestão local, sem a credencial interna do gateway e sem enviar o token do app ao gateway? [Consistência, Spec §FR-032] {auto}
- [x] CHK004 - As recusas da API tratadas pelo app estão enumeradas com mensagem em português e próximo passo? [Completude, Spec §FR-032; contracts/tauri-commands.md "Tokens e registros"] {auto}
- [x] CHK005 - Cada novo `ErrorCode` (`tunnelNotConfigured`, `tunnelTokenFileInvalid`, `gatewayUnhealthy`, `tunnelStartFailed`, `tunnelStopFailed`, `tunnelRunning`) tem condição de disparo e mensagem? [Completude, contracts/tauri-commands.md "Error Responses"] {auto}
- [x] CHK006 - Decimais (`cost_cap_usd`, `computed_usd`) são tratados como string sem conversão numérica no app? [Consistência, Spec §FR-023; Plan §Convenções de Borda] {auto}
- [x] CHK007 - Campos e valores aditivos desconhecidos do contrato não quebram o app (sem `deny_unknown_fields` nos espelhos da API)? [Cobertura, Spec §FR-025, SC-009; Plan §Convenções de Borda] {auto}
- [x] CHK008 - A convenção de case do envelope de resposta de `gateway_token_revoke` (`token` + `cancelled_generations`, snake_case) é coerente com a regra "tipos próprios do app em camelCase, espelhos da API em snake_case" (como em `CutResult.cancelledGenerations`)? [Resolvido na tarefa 1.6.1: o contrato publicado responde `{"token": GatewayToken, "cancelled_generations": 0}` (gateway-local-http.md, `POST .../revoke`); o envelope é espelho da API, logo snake_case, e `CutResult.cancelledGenerations` é tipo composto pelo núcleo, logo camelCase; Plan §Convenções de Borda (duas linhas novas); data-model `RevokeTokenResult`/`RevokeAllResult`] {auto}
- [x] CHK009 - Há requisito de detecção do fim da paginação de tokens e registros, dado que o contrato lista por `limit` (1 a 500) e `offset` e responde `{"tokens": [...]}` sem total? [Resolvido na tarefa 1.3.1: Spec §FR-044 (fim por página curta; página cheia mantém "Carregar mais" e a vazia declara o fim; dedup por `id`), §FR-021, §FR-025; contracts/tauri-commands.md "Fim da paginação"] {auto}
- [x] CHK010 - Há tempos-limite definidos para as chamadas HTTP à API (emitir, listar, revogar, revoke-all, registros), e não só para as esperas do túnel (15 s, 120 s, 30 s)? [Resolvido na tarefa 1.3.2: as chamadas de gestão herdam os tempos do `ApiClient::new` (conexão 2 s, `limits.rs:18`; pedido 60 s, `limits.rs:21`), sem valor novo; contracts/tauri-commands.md "Tempos-limite"; Plan §Technical Context e R5; medição no quickstart cenários 3 e 5] {auto}

## Idempotência e consistência de operações

- [x] CHK011 - Ligar, desligar, revogar token já revogado, corte repetido e apagar registros têm resultado idempotente especificado? [Completude, Spec §FR-005, §FR-016, §FR-022, US1-5, US3-4] {auto}
- [x] CHK012 - A não-idempotência de emitir token e a ausência de repetição automática em falha de transporte estão especificadas? [Cobertura, contracts/tauri-commands.md "Tokens e registros"] {auto}
- [x] CHK013 - As partes do corte são independentes, com resultado por parte e `complete` só quando ambas dão certo? [Clareza, Spec §FR-015; data-model.md `CutResult`] {auto}
- [x] CHK014 - FR-033 ("recusando a segunda operação") e FR-015 (partes independentes) se alinham quando o gate está ocupado durante o corte? O plan resolve (túnel "busy", revogação tentada assim mesmo), mas a spec ainda diz "recusando". [Resolvido na tarefa 1.6.2: Spec §FR-033 reescrito com a exceção do corte, alinhado a §FR-015; Plan research D8] {auto}
- [x] CHK015 - As operações de ciclo de vida (ligar, desligar, cortar, parar infraestrutura) estão no mesmo gate, inclusive entre instâncias do app, e a gestão de tokens fica fora do gate? [Consistência, Spec §FR-033; Plan research D8] {auto}

## Comandos Tauri e processos externos

- [x] CHK016 - As pré-condições de `tunnel_start` estão ordenadas e cobrem gate, runtime, repositório, arquivo do token e saúde do gateway, sem executar nada em falha? [Completude, Spec §FR-004; contracts/tauri-commands.md `tunnel_start`] {auto}
- [x] CHK017 - Desligar é exigido sem a API no ar e ligar só com o gateway `running`+`healthy`? [Consistência, Spec §FR-004; contracts/tauri-commands.md `tunnel_stop`] {auto}
- [x] CHK018 - Os comandos de ligar e desligar vêm do README e do compose, sem `--wait` nem `--no-deps` não documentados? [Rastreabilidade, Spec §FR-005; Plan research D4] {auto}
- [x] CHK019 - O texto do comando manual de desligar tem fonte, forma absoluta, quoting POSIX e regra para contexto Docker desconhecido? [Clareza, Spec §FR-013c; Plan research D5] {auto}
- [x] CHK020 - O critério de cada estado do túnel a partir do `compose ps` está definido, inclusive falha da sondagem e runtime fora de `ready`? [Completude, Spec §FR-001, §Lacunas; Plan research D2] {auto}
- [x] CHK021 - O critério de estados depende de uma forma de saída de `compose ps` ainda não observada; há requisito de captura de fixture e de tratamento de linha ilegível como `problem`? [Resolvido na tarefa 1.3.3 como requisito: contracts/external-processes.md "Requisitos da captura e do parser" (captura da fixture com comando, versão e data; linha ilegível ou sem `Service`/`State` = `problem`); quickstart cenário 11 passo 5; a captura em si segue como tarefa de implementação (R1)] {auto}
- [x] CHK022 - A saída do app com o túnel ligado tem contrato de canal e de decisão cobrindo as cinco escolhas e os dois tipos de pergunta? [Completude, Spec §FR-013; data-model.md `ExitPrompt`; contracts/tauri-commands.md `sharing_exit_decide`] {auto}
- [x] CHK023 - A alteração de `stop_stack` (desligar o túnel antes do `down.sh`, interromper em falha) e a do `Conversation.gateway_token_id` são aditivas e rastreáveis a FR-006 e FR-028? [Consistência, Spec §FR-006, §FR-028; contracts/tauri-commands.md "Alterações em comandos existentes"] {auto}
- [x] CHK024 - A recusa de trocar o arquivo do token com o túnel ligado (`tunnelRunning`) aparece como requisito da spec? Hoje só existe no contrato do plan. [Resolvido na tarefa 1.3.4: Spec §FR-009 (recusa de trocar o arquivo com o túnel ligado ou ligando, `tunnelRunning`), §US6-5; quickstart cenário 4 passo 7] {auto}
- [x] CHK025 - Os motivos de recusa do arquivo do token na spec (inexistente, não comum, vazio, dentro do repositório, ilegível) estão alinhados aos do plan (link simbólico, caracteres que quebram o `.env`, permissão ampla)? [Resolvido na tarefa 1.6.3: Spec §US6-2 e §FR-009 alinhados aos motivos de `TunnelConfig.status` e research D6 (não absoluto, link simbólico, caracteres que quebram o `.env`; permissão ampla só aviso); data-model `TunnelConfig`; quickstart cenário 4 passo 6] {auto}
- [x] CHK026 - A ausência de dependência nova e a licença da imagem do `cloudflared` estão registradas? [Rastreabilidade, Spec §FR-039; Plan research D13] {auto}

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`/`[Ambiguity]`/`[Conflict]`/`[Assumption]`)
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto
- Destino dos gaps: `[Ambiguity]`/`[Conflict]` para `/clarify`; `[Gap]` para `/create-tasks` (tarefa "definir/especificar X"); `{humano}` antes de `/execute-task`
