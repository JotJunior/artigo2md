# Tarefas artigo2md - Compartilhamento externo no app desktop (desktop-sharing)

Escopo: backlog da feature `desktop-sharing` (spec, plan, research, data-model, contratos e quickstart em `docs/specs/desktop-sharing/`): área "Compartilhamento" do app desktop (túnel com aviso, tokens do gateway, registro de acessos e custo, corte de todo acesso externo, conversas externas na lista do assistente, política de saída). Inclui o fechamento dos gaps e das ambiguidades abertos nos checklists `ux`, `api` e `security`. Nomes de comandos, tipos e arquivos citados são `[PROPOSTA]` do plan, herdados sem alteração; nenhum contrato, rota ou campo é criado por este backlog.

**Legenda de status:**
- `[ ]` Pendente
- `[~]` Em andamento
- `[x]` Concluido
- `[!]` Bloqueado

**Legenda de criticidade:**
- `[C]` Critico - Impacto financeiro direto ou bloqueante
- `[A]` Alto - Funcionalidade essencial
- `[M]` Medio - Necessario mas sem urgencia imediata

> **Regra de gate (Constitution IV)**: nenhuma tarefa de código é dada como concluída com testes vermelhos. Gate de testes por tarefa de código: `uv run pytest` (inalterado e verde), `cargo test --locked` em `desktop/src-tauri` (com `~/.cargo/bin` no `PATH`) e `npm test` em `desktop/`. O ambiente deste worktree ainda não tem dependências instaladas; instalar é decisão do operador (`desktop/README.md`).
>
> **Regra de veracidade**: toda subtarefa que escreve valor, rota, campo ou texto de sistema externo cita a fonte (código, contrato publicado, README, compose ou documentação oficial já registrada em `research.md`); sem fonte, vira bloqueio humano, nunca suposição.

---

## FASE 1 - Pendências humanas e fechamento dos requisitos (checklists)

### 1.1 Pendências humanas (bloqueiam o primeiro execute-task) `[A]`

Ref: checklists/ux.md CHK026, CHK030; checklists/security.md CHK006, CHK010, CHK028 (itens `{humano}`; o agente não resolve nem inventa valores)

- [x] 1.1.1 Decisão do dono do produto sobre o critério de contraste (ux CHK026): fornecer fonte oficial e limiares, ou aceitar manter como PROPOSTA (FR-036) — Resolvido (block-002 item 1, dec-032): contraste pelos tokens do app, sem limiar próprio; spec FR-036
- [x] 1.1.2 Decisão do dono do produto sobre as metas de 2 minutos (SC-001) e 10 segundos (SC-003) (ux CHK030): confirmar, ajustar ou manter como PROPOSTA — Resolvido (block-002 item 2, dec-032): SC-001 e SC-003 confirmadas, marca PROPOSTA removida; spec, plan e quickstart
- [x] 1.1.3 Decisão do dono do produto sobre o valor do token na área de transferência (security CHK006): tratar como requisito (por exemplo, o que a janela deve dizer) ou aceitar como risco residual do plan — Resolvido (block-002 item 3, dec-032): risco residual aceito, não vira requisito; spec FR-020 e "Riscos residuais aceitos"
- [x] 1.1.4 Validação pelo dono do produto da repetição do aviso a cada ligação (security CHK010), hoje premissa do agente em Clarifications — Resolvido (block-002 item 4, dec-032): repetição do aviso validada; spec Clarifications
- [x] 1.1.5 Aceite pelo dono do produto dos riscos residuais do plan (security CHK028): token copiado na área de transferência, TOCTOU do bind do arquivo do token, token do túnel não invalidado pelo corte, F1/R7 `needs_validation` — Resolvido (block-002 item 5, dec-032): riscos residuais aceitos, R7 pela recusa de iniciar (spec FR-043, condicionada à tarefa 3.5)
- [x] 1.1.6 Registrar cada resposta como Decisão auditável, refletir na spec/plan quando houver mudança de requisito e marcar o item correspondente nos checklists com a citação da resposta — Resolvido: dec-032 (resposta ao block-002) e dec da FASE 1; spec, plan, data-model, contracts, research (Decision 14), quickstart e os três checklists atualizados

### 1.2 Fechar gaps de UX nos requisitos `[M]`

Ref: checklists/ux.md CHK006, CHK017; spec.md US1, US4, US5, FR-002, FR-013, FR-014, FR-026

- [x] 1.2.1 Especificar os estados vazios (CHK006): nenhum token emitido, registro de acessos vazio, nenhuma conversa externa, nenhum projeto ativo para escolher na emissão; texto em português e ação sugerida de cada um — Resolvido: spec FR-041, US1-9, US4-6
- [x] 1.2.2 Acrescentar à spec (cenário de aceitação ou FR) o comportamento da emissão sem projeto ativo, coerente com FR-018 ("só projetos ativos") — Resolvido: spec US1-8 e FR-041(d)
- [x] 1.2.3 Especificar o que acontece ao fechar sem escolher (Esc, clique fora, botão de fechar, CHK017) nos diálogos de saída, de corte e de apagar registro, alinhado ao que FR-002 e FR-013(a) já definem para "Cancelar"; nada é executado ao fechar sem escolher — Resolvido: spec FR-042, US3-7, US4-7; data-model `ExitChoice`
- [x] 1.2.4 Refletir os requisitos novos em `quickstart.md` (cenários verificáveis) e em `contracts/tauri-commands.md` quando afetarem contrato — Resolvido: quickstart cenários 4, 5 e 11; contracts/tauri-commands.md; data-model
- [x] 1.2.5 Marcar CHK006 e CHK017 em `checklists/ux.md` com a referência ao texto novo da spec — Resolvido: ux CHK006 e CHK017 marcados

### 1.3 Fechar gaps de contrato (API e processos externos) `[A]`

Ref: checklists/api.md CHK009, CHK010, CHK021, CHK024; docs/specs/chat-gateway/contracts/gateway-local-http.md; research.md D2

- [x] 1.3.1 Ler `gateway-local-http.md` e especificar a detecção do fim da paginação de tokens e de registros (CHK009), dado que a resposta traz `limit` e `offset` sem total; registrar a regra em FR-021/FR-025 e em `contracts/tauri-commands.md` — Resolvido: spec FR-044 (+ FR-021 e FR-025); contracts/tauri-commands.md "Fim da paginação"
- [x] 1.3.2 Levantar os tempos-limite HTTP já existentes em `desktop/src-tauri/src/api_client.rs` e os usados pelo chat e especificar o tempo-limite de cada chamada de gestão (CHK010); valor sem fonte fica `[PROPOSTA — a validar]` com medição no quickstart — Resolvido: chamadas de gestão herdam 2 s/60 s do `ApiClient` (`limits.rs:18,21`); contracts/tauri-commands.md "Tempos-limite"; plan R5; medição no quickstart
- [x] 1.3.3 Especificar o requisito de captura da fixture de `compose ps` e de tratamento de linha ilegível como `problem` (CHK021, R1) em `contracts/external-processes.md` e no quickstart — Resolvido: contracts/external-processes.md "Requisitos da captura e do parser"; quickstart cenário 11 passo 5
- [x] 1.3.4 Trazer para a spec (FR-009/US6) a recusa de trocar o arquivo do token com o túnel ligado, `tunnelRunning` (CHK024) — Resolvido: spec FR-009 e US6-5
- [x] 1.3.5 Marcar CHK009, CHK010, CHK021 e CHK024 em `checklists/api.md` com a referência ao texto novo — Resolvido: api CHK009, CHK010, CHK021 e CHK024 marcados

### 1.4 Fechar gaps de segurança nos requisitos `[C]`

Ref: checklists/security.md CHK005, CHK007, CHK012; research.md D3, D6; plan.md §Segurança, R7

- [x] 1.4.1 Mover para a spec (FR-009 e US6 cenário 2) os requisitos de validação que protegem o `.env`: recusa de link simbólico, de caracteres de controle, `$`, aspas, `#` e espaço nas pontas (CHK005, research D6) — Resolvido: spec FR-009 e US6-2
- [x] 1.4.2 Acrescentar à spec (FR-010 e FR-014/FR-015) que o corte não invalida o token do túnel da Cloudflare e que o guia orienta rotacioná-lo em suspeita de vazamento, com a fonte de research D3 (CHK007) — Resolvido: spec FR-010 (passo "Rotate token") e FR-014 (corte não invalida o token do túnel)
- [x] 1.4.3 Especificar o requisito que impede o `cloudflared` de subir sem o aviso por outro caminho (`COMPOSE_PROFILES=tunnel` no `stack/.env`, CHK012, R7): recusa de iniciar a infraestrutura e de ligar o túnel enquanto a linha existir, condicionada ao resultado da verificação da tarefa 3.5 — Resolvido: spec FR-043, condicionado ao resultado da tarefa 3.5
- [x] 1.4.4 Marcar CHK005, CHK007 e CHK012 em `checklists/security.md` com a referência ao texto novo — Resolvido: security CHK005, CHK007 e CHK012 marcados

### 1.5 Reconciliar a spec nas ambiguidades e conflitos de UX `[A]`

Ref: checklists/ux.md CHK014, CHK015, CHK019, CHK020, CHK021; spec.md FR-007, FR-014, FR-018, FR-021, FR-023, FR-029

- [x] 1.5.1 Definir "passo de interação" em FR-014/US3-5 e declarar que a confirmação entra na conta (CHK014) — Resolvido: spec FR-014 (definição de passo; a confirmação entra na conta) e US3-5
- [x] 1.5.2 Resolver o conflito FR-007 x FR-014 (CHK015): definir de onde o corte é alcançável com o túnel desligado e tokens ativos; registrar Decisão com opções e, se a opção exigir consulta nova da API pela barra de status, registrar bloqueio humano em vez de decidir sozinho — Resolvido por Decisão (opção A; a opção B exigiria consulta nova da API pela barra de status e não foi adotada): spec FR-014(b), FR-007, US3-6; research Decision 14
- [x] 1.5.3 Definir o formato de entrada de validade (data, hora e fuso) e de teto (separador decimal em pt-BR, casas) conciliado com FR-023 "exatamente como recebidos" e com o formato do contrato (CHK019, data-model `IssueTokenInput`) — Resolvido: spec FR-018 e FR-023; data-model `IssueTokenInput`
- [x] 1.5.4 Definir um único mecanismo de navegação de páginas para tokens e registros (CHK020), em US1-7, US4-5 e FR-021 — Resolvido: spec FR-044, US1-7, US4-5
- [x] 1.5.5 Definir o alcance do filtro por origem da lista do assistente (CHK021): só conversas carregadas ou todas as páginas; ajustar FR-029 e research D11 — Resolvido: spec FR-029 e US5-2; research Decision 11
- [x] 1.5.6 Marcar CHK014, CHK015, CHK019, CHK020 e CHK021 em `checklists/ux.md` — Resolvido: ux CHK014, CHK015, CHK019, CHK020 e CHK021 marcados

### 1.6 Reconciliar a spec nos conflitos de contrato `[A]`

Ref: checklists/api.md CHK008, CHK014, CHK025; spec.md FR-033, FR-015, US6-2; plan.md §Convenções de Borda

- [x] 1.6.1 Conferir no contrato publicado as chaves da resposta de revogação e alinhar a regra de case de `gateway_token_revoke` (`token`, `cancelled_generations`) em `plan.md` §Convenções de Borda e `data-model.md` (CHK008) — Resolvido: plan "Convenções de Borda" e data-model `RevokeTokenResult`/`RevokeAllResult`, conferidos no contrato publicado
- [x] 1.6.2 Reescrever FR-033 para que "recusando a segunda operação" não contradiga FR-015 no corte: a parte túnel sai como "outra operação em andamento" e a revogação é tentada assim mesmo (CHK014, research D8) — Resolvido: spec FR-033 com a exceção do corte
- [x] 1.6.3 Alinhar os motivos de recusa de US6-2 aos de `TunnelConfig.status` e research D6: link simbólico, caracteres que quebram o `.env`, caminho não absoluto, permissão ampla como aviso (CHK025) — Resolvido: spec FR-009 e US6-2 alinhados a `TunnelConfig.status` e research D6
- [x] 1.6.4 Marcar CHK008, CHK014 e CHK025 em `checklists/api.md` e reexecutar a leitura dos três checklists conferindo que nenhum `[Gap]`/`[Conflict]` ficou aberto sem destino — Resolvido: api CHK008, CHK014 e CHK025 marcados; releitura dos três checklists (84 itens): nenhum `[Gap]`/`[Conflict]`/`[Ambiguity]` aberto sem destino

---

## FASE 2 - Fundação do núcleo Rust

### 2.1 Novos códigos de erro e mensagens `[A]`

Ref: contracts/tauri-commands.md "Error Responses"; FR-035; Constitution III

- [x] 2.1.1 Escrever o teste (vermelho) que exige os seis códigos novos em `ErrorCode::ALL` e em `ERROR_CODES` de `desktop/src/lib/types.ts` (`tunnelNotConfigured`, `tunnelTokenFileInvalid`, `gatewayUnhealthy`, `tunnelStartFailed`, `tunnelStopFailed`, `tunnelRunning`)
- [x] 2.1.2 Acrescentar os códigos em `desktop/src-tauri/src/error.rs` (serialização `{code, detail: null}`) e em `ERROR_CODES`
- [x] 2.1.3 Acrescentar a mensagem em português de cada código em `desktop/src/lib/messages.ts`, sem código técnico como mensagem principal
- [x] 2.1.4 Rodar `desktop/tests/contract.test.ts` e `cargo test --locked` do módulo de erros até ficarem verdes

### 2.2 Operações de ciclo de vida do túnel no gate único `[A]`

Ref: FR-033; research D8; desktop/src-tauri/src/stack/instance_lock.rs

- [x] 2.2.1 Escrever os testes (vermelhos) de que `StartTunnel`, `StopTunnel` e `CutAccess` ocupam o mesmo gate de `InstanceGate::begin` e que uma segunda tentativa recebe `OperationInProgress`/`AnotherInstance`
- [x] 2.2.2 Acrescentar os três `OperationKind` em `desktop/src-tauri/src/stack/instance_lock.rs` e tratá-los no mapeamento de operação para texto/etapa
- [x] 2.2.3 Garantir que a gestão de tokens (emitir, listar, revogar um, registros) não passa pelo gate, com teste
- [x] 2.2.4 Rodar `cargo test --locked` em `desktop/src-tauri`

### 2.3 Configurações do compartilhamento (`sharing-settings.json`) `[A]`

Ref: FR-008, FR-013(b); research D7; data-model `SharingSettings`

- [x] 2.3.1 Escrever os testes (vermelhos) de leitura/gravação: padrão `exitPolicy = "ask"`, `publicAddress` nulo, modo `0600`, gravação atômica, `deny_unknown_fields` com `#[serde(default)]`, arquivo ilegível volta aos padrões
- [x] 2.3.2 Criar `desktop/src-tauri/src/sharing/settings.rs` no padrão de `stack/stack_settings.rs`
- [x] 2.3.3 Validar `publicAddress` (texto, 1 a 2048 caracteres sem caractere de controle, `[PROPOSTA]`) sem nenhuma verificação de rede (FR-008)
- [x] 2.3.4 Teste de que o arquivo guarda só `exitPolicy` e `publicAddress`, e nunca tokens
- [x] 2.3.5 Rodar `cargo test --locked` em `desktop/src-tauri`

### 2.4 Arquivo do token do túnel: validação e registro no `.env` `[C]`

Ref: FR-009, US6; research D6; data-model `TunnelConfig`; checklists/security.md CHK003, CHK004, CHK005

- [x] 2.4.1 Escrever os testes (vermelhos) de `status`: `notConfigured`, `ok`, `notAbsolute`, `missing`, `notRegularFile`, `empty`, `unreadable`, `insideRepo`, `unsupportedChars`, incluindo link simbólico recusado e caminho com `$`, aspas, `#`, controle e espaço nas pontas
- [x] 2.4.2 Criar `desktop/src-tauri/src/sharing/token_file.rs` com a validação por `symlink_metadata`, tamanho pelo `metadata` e abertura sem ler bytes do conteúdo, reutilizando `is_forbidden` de `stack/data_dir.rs` para a regra "fora do repositório"
- [x] 2.4.3 Estender `EnvEdits` e `edit` em `desktop/src-tauri/src/stack/env_file.rs` com `tunnel_token_file` (chave `ARTIGO2MD_TUNNEL_TOKEN_FILE`), preservando as demais linhas byte a byte e o modo `0600`
- [x] 2.4.4 Teste de que o conteúdo do arquivo nunca é lido, exibido nem registrado (arquivo com marcador conhecido e busca nos logs e no `.env`)
- [x] 2.4.5 Aviso (não recusa) para permissão de leitura por grupo/outros em `wideMode`, `[PROPOSTA]`
- [x] 2.4.6 Rodar `cargo test --locked` em `desktop/src-tauri`

### 2.5 Sondagem do estado do túnel (`compose ps`) `[A]`

Ref: FR-001, SC-006; research D2; contracts/external-processes.md; plan.md R1; checklists/api.md CHK020, CHK021

- [x] 2.5.1 Capturar a saída real de `compose ps --all --format json` num projeto Compose isolado (sem subir o perfil `tunnel`) e gravar `desktop/src-tauri/src/sharing/fixtures/compose-ps.jsonl` com comando, versão do Compose e data no cabeçalho do teste (R1)
- [x] 2.5.2 Escrever os testes (vermelhos) da tabela de estados da research D2: `off`, `on`, `problem` (incluindo sondagem falha e JSON ilegível, nunca `on`), runtime fora de `ready` como `off` com `runtimeUnavailable`
- [x] 2.5.3 Criar `desktop/src-tauri/src/sharing/mod.rs` com `TunnelStatus`, `TunnelConfig` e o parser tolerante a chaves a mais e a menos (`Service`, `State`, `Health`)
- [x] 2.5.4 Teste de que "ligado" nunca é afirmado sem o `State = running` do `cloudflared` e o `gateway` `running`+`healthy` no mesmo ciclo (SC-006)
- [x] 2.5.5 Se a captura real divergir do documentado, ajustar o parser e registrar a divergência em Decisão
- [x] 2.5.6 Rodar `cargo test --locked` em `desktop/src-tauri`

---

## FASE 3 - Túnel no núcleo

### 3.1 Ligar e desligar o túnel `[C]`

Ref: FR-002 a FR-005, SC-002; research D4; contracts/tauri-commands.md `tunnel_start`/`tunnel_stop`; contracts/external-processes.md

- [x] 3.1.1 Escrever os testes (vermelhos) com `docker` falso em script: `privacyNoticeConfirmed != true` retorna `confirmationRequired` com zero chamadas; ordem das pré-condições (gate, runtime, repositório, arquivo do token revalidado, gateway saudável) sem executar nada em falha
- [x] 3.1.2 Criar `desktop/src-tauri/src/sharing/tunnel.rs` com `--profile tunnel up --detach cloudflared` e espera de até 15 s por `running` (`[PROPOSTA]`), sem `--wait` nem `--no-deps`
- [x] 3.1.3 Implementar o desligar (`--profile tunnel stop cloudflared`) que funciona sem a API no ar, com tempo-limite de 30 s (`[PROPOSTA]`)
- [x] 3.1.4 Idempotência: já ligado/desligado devolve `alreadyInState` sem executar o Docker
- [x] 3.1.5 Teste de que nenhum argumento nem variável de ambiente carrega o token do túnel (FR-009) e de que o app nunca liga o túnel sozinho (FR-003)
- [x] 3.1.6 Rodar `cargo test --locked` em `desktop/src-tauri`

### 3.2 Comando manual de desligar `[A]`

Ref: FR-013(c), US3-3; research D5; checklists/api.md CHK019

- [x] 3.2.1 Escrever os testes (vermelhos) do texto do comando: caminhos absolutos entre aspas simples POSIX com `'` interno como `'\''` e omissão de `--context` sem contexto conhecido
- [x] 3.2.2 Implementar a geração do texto a partir de `StackSettings.repo_path` e `DockerEnv.context`, sem executar nada
- [x] 3.2.3 Teste com repositório de caminho com espaço e com aspa simples
- [x] 3.2.4 Rodar `cargo test --locked` em `desktop/src-tauri`

### 3.3 Estado do túnel no `InfraSnapshot` e no temporizador `[A]`

Ref: FR-001, FR-037; research D2; desktop/src-tauri/src/stack/mod.rs

- [x] 3.3.1 Escrever os testes (vermelhos) de que `InfraSnapshot.tunnel` vem da sondagem a cada rodada do temporizador de 2 s quando o runtime está `ready` e o repositório está ok, e é `off` com `runtimeUnavailable` sem runtime
- [x] 3.3.2 Acrescentar `tunnel: TunnelStatus` ao `InfraSnapshot` e a sondagem ao tick em `stack/mod.rs`, mais o tipo espelho em `desktop/src/lib/types.ts`
- [x] 3.3.3 Estado `starting` vindo da operação em andamento do próprio app, não do Compose
- [x] 3.3.4 Teste de que nenhuma abertura do app ou início da infraestrutura leva a `starting`/`on` (FR-003)
- [x] 3.3.5 Rodar `cargo test --locked` em `desktop/src-tauri` e `npm test` em `desktop/`

### 3.4 "Parar infraestrutura" também desliga o túnel `[A]`

Ref: FR-006, SC-005; research D10; desktop/src-tauri/src/stack/lifecycle.rs

- [x] 3.4.1 Escrever os testes (vermelhos) com `docker` falso: com `cloudflared` ligado, `stop cloudflared` roda antes do `down.sh`; falha do `stop` interrompe antes do `down.sh` com `tunnelStopFailed`
- [x] 3.4.2 Alterar `stop_stack` e o atalho "já estava parado" para considerar o `cloudflared`
- [x] 3.4.3 Teste de que, ao fim da parada, o `ps` falso não mostra `cloudflared` em execução (SC-005)
- [x] 3.4.4 Registrar na documentação do quickstart que o efeito do `down.sh` com contêiner parado anexado à rede `edge` (R3) é conferência manual do operador
- [x] 3.4.5 Rodar `cargo test --locked` em `desktop/src-tauri`

### 3.5 Guarda contra o `cloudflared` subir sem o aviso (R7) `[C]`

Ref: checklists/security.md CHK012; plan.md R7, §Segurança; spec FR-003 (texto novo da tarefa 1.4.3)

- [x] 3.5.1 Verificar com `… config --services` num projeto Compose isolado e sem subir nada se uma linha `COMPOSE_PROFILES=tunnel` no `.env` faz o `cloudflared` entrar nos serviços, e registrar o resultado em Decisão com a saída observada (quickstart cenário 10, passo 5; requisito FR-043)
- [x] 3.5.2 Escrever os testes (vermelhos) que refletem o resultado: se entrar, o núcleo recusa iniciar a infraestrutura e ligar o túnel enquanto o `.env` tiver `COMPOSE_PROFILES`, com mensagem em português que explica como remover a linha
- [x] 3.5.3 Implementar a recusa conforme o resultado observado (ou registrar a dispensa com a evidência, se não entrar)
- [x] 3.5.4 Rodar `cargo test --locked` em `desktop/src-tauri`

### 3.6 Política de saída com o túnel ligado `[A]`

Ref: FR-013; research D5, D9; data-model `ExitPrompt`; contracts/tauri-commands.md `sharing_exit_watch`/`sharing_exit_decide`

- [x] 3.6.1 Escrever os testes (vermelhos) das cinco escolhas (`stopAndExit`, `exitWithoutStopping`, `cancel`, `retry`, `exitAnyway`) e dos dois tipos de pergunta (`ask`, `stopFailed`), com `exitPolicy` `ask`, `stopAndExit` e `exitWithoutStopping`
- [x] 3.6.2 Criar `desktop/src-tauri/src/sharing/exit.rs` com o canal `ExitPrompt` e a decisão
- [x] 3.6.3 Estender `intercept_close` em `desktop/src-tauri/src/lib.rs` com a etapa anterior à atual, usando sondagem fresca; sem canal registrado, usar o diálogo nativo do `tauri-plugin-dialog`
- [x] 3.6.4 Teste de que, sem túnel ligado, a saída segue o comportamento existente sem pergunta (FR-013d) e de que a falha ao desligar nunca encerra em silêncio
- [x] 3.6.5 Teste de concorrência: a saída que desliga obedece FR-033
- [x] 3.6.6 Rodar `cargo test --locked` em `desktop/src-tauri`

### 3.7 Comandos Tauri de túnel, configuração e saída `[A]`

Ref: contracts/tauri-commands.md; plan.md §Convenções de Borda

- [x] 3.7.1 Escrever o teste (vermelho) da lista fechada de comandos do módulo (padrão `CHAT_COMMANDS`) e de que nenhum nome contém palavra barrada pela guarda de `project_commands.rs`
- [x] 3.7.2 Criar `desktop/src-tauri/src/sharing/commands.rs` com `tunnel_start`, `tunnel_stop`, `tunnel_manual_stop_command`, `tunnel_token_file_pick`, `tunnel_token_file_save`, `sharing_settings_get`, `sharing_settings_save`, `sharing_exit_watch` e `sharing_exit_decide`, com `deny_unknown_fields` na entrada e erro `{code, detail: null}`
- [x] 3.7.3 Recusa `tunnelRunning` em `tunnel_token_file_save` com o túnel `on`/`starting`
- [x] 3.7.4 Registrar os comandos em `generate_handler!` de `desktop/src-tauri/src/lib.rs`
- [x] 3.7.5 Teste de que nenhuma resposta de comando contém o token do app nem o conteúdo do arquivo do token
- [x] 3.7.6 Rodar `cargo test --locked` em `desktop/src-tauri`

---

## FASE 4 - Cliente do gateway e corte de acesso

### 4.1 Cliente HTTP das rotas de gestão local `[A]`

Ref: FR-018 a FR-023, FR-025, FR-032; docs/specs/chat-gateway/contracts/gateway-local-http.md; research D1; plan.md §Convenções de Borda; resultados das tarefas 1.3.1, 1.3.2 e 1.6.1

- [x] 4.1.1 Escrever os testes (vermelhos) com servidor HTTP falso (`test_http.rs`) para emitir, listar, revogar um, ler registros e apagar registros, usando só as rotas do contrato e o token do app em `127.0.0.1`
- [x] 4.1.2 Criar `desktop/src-tauri/src/api_client/gateway.rs` e `mod gateway` em `api_client.rs`, com espelhos sem `deny_unknown_fields`, decimais como `String` e `state`/`blocked_reason`/`outcome`/`method`/`source` como `String`
- [x] 4.1.3 Aplicar a regra de fim de paginação e os tempos-limite definidos em 1.3.1 e 1.3.2; emitir não é repetido automaticamente em falha de transporte
- [x] 4.1.4 Mapear as recusas da API (`app_token_invalid`, `assistant_not_configured`, `origin_not_allowed`, `not_found`, `validation_failed`, `invalid_request`, `database_unavailable`, `internal_error`) para mensagem em português com próximo passo, e falha de transporte para `apiUnavailable`
- [x] 4.1.5 `IssuedToken` com `Debug` mascarado e valor registrado no `Masker` antes de qualquer log (FR-020)
- [x] 4.1.6 Teste de que o app não usa a credencial interna do gateway nem envia o token do app ao gateway (FR-032)
- [x] 4.1.7 Rodar `cargo test --locked` em `desktop/src-tauri`

### 4.2 Comandos Tauri de tokens e registros `[A]`

Ref: contracts/tauri-commands.md "Tokens e registros"; FR-021, FR-022, FR-025, FR-026

- [x] 4.2.1 Escrever os testes (vermelhos) de `gateway_token_issue`, `gateway_token_list`, `gateway_token_revoke`, `gateway_access_records_list` e `gateway_access_records_clear`, incluindo revogar token já revogado como sucesso sem efeito novo
- [x] 4.2.2 Implementar os comandos em `desktop/src-tauri/src/sharing/commands.rs` com páginas de 100 e `limit`/`offset` do contrato — Resolvido: `limit` e `offset` vêm da interface (páginas de 100, `PAGE_SIZE`); parâmetros planos (`label`, `projectIds`, `expiresAt`, `costCapUsd`, `tokenId`) e validação do formato do contrato antes de enviar
- [x] 4.2.3 Registrar os comandos em `generate_handler!` e na lista fechada testada
- [x] 4.2.4 Teste de que valor de `outcome`, `method` ou `source` desconhecido atravessa o IPC sem erro (SC-009)
- [x] 4.2.5 Rodar `cargo test --locked` em `desktop/src-tauri`

### 4.3 Corte de todo acesso externo `[C]`

Ref: FR-014 a FR-017, SC-003; research D8; contracts/tauri-commands.md `sharing_cut_all`; data-model `CutResult`

- [x] 4.3.1 Escrever os testes (vermelhos) das combinações: tudo certo; API fora do ar com Docker ok; Docker indisponível com API ok; nada ligado e sem tokens (idempotente, `nothingToCut`); gate ocupado (`tunnel: "busy"` e revogação tentada assim mesmo); `confirmed != true` recusado
- [x] 4.3.2 Criar `desktop/src-tauri/src/sharing/cut.rs` com as duas partes independentes e `complete` verdadeiro só quando ambas dão certo
- [x] 4.3.3 Contagens `revokedTokens` e `cancelledGenerations` só da resposta da API de revogar todos (nunca estimadas)
- [x] 4.3.4 Comando `sharing_cut_all` registrado e testado; nenhuma parte religa nada automaticamente (FR-017)
- [x] 4.3.5 Medir o tempo do corte com o servidor falso e registrar para a conferência real do cenário 5 do quickstart — Resolvido: 0 a 1 ms em 3 execuções com servidor falso e túnel simulado (quickstart cenário 5, passo 9); a medição real continua manual
- [x] 4.3.6 Rodar `cargo test --locked` em `desktop/src-tauri`

### 4.4 Identificador de token em `Conversation` (núcleo) `[M]`

Ref: FR-028; research D11; docs/specs/chat-engine/contracts/chat-http.md (campo `gateway_token_id`)

- [x] 4.4.1 Escrever o teste (vermelho) de que `gateway_token_id` (inteiro ou nulo) é passado adiante sem transformação em `conversation_list` e `conversation_get`, e de que a ausência do campo não quebra a leitura — Resolvido: fixture `tests/fixtures/chat-contract.json` ganhou `gateway_token_id: null` (o teste de contrato compara as chaves com o Rust)
- [x] 4.4.2 Acrescentar `gateway_token_id: Option<i64>` em `desktop/src-tauri/src/chat/types.rs` e em `Conversation` de `desktop/src/lib/chat.ts`
- [x] 4.4.3 Rodar `cargo test --locked` em `desktop/src-tauri` e `npm test` em `desktop/`

---

## FASE 5 - Interface: base, túnel e configuração

### 5.1 Tipos, wrappers e store da área `[A]`

Ref: plan.md §Source Code; data-model.md; research D1

- [x] 5.1.1 Escrever os testes (vermelhos) do store: tokens paginados, cache de rótulos, estado do túnel vindo do snapshot, e ausência de qualquer persistência do valor do token (`localStorage` e afins)
- [x] 5.1.2 Acrescentar `View "sharing"`, `TunnelStatus`, `TunnelConfig`, `SharingSettings`, `CutResult`, `ExitPrompt`, `GatewayToken`, `AccessRecord` em `desktop/src/lib/types.ts`
- [x] 5.1.3 Criar `desktop/src/lib/sharing.ts` (`call<T>` dos comandos) e `desktop/src/lib/sharing.svelte.ts` (store)
- [x] 5.1.4 Rodar `npm test` em `desktop/`

### 5.2 Catálogo de mensagens em português `[A]`

Ref: FR-035, SC-007, SC-009; docs/specs/chat-gateway/data-model.md (lista fechada de `outcome`)

- [x] 5.2.1 Escrever os testes (vermelhos) de que todo texto da feature está em português e de que `outcome`, `method` e `source` desconhecidos aparecem pelo valor original
- [x] 5.2.2 Extrair da lista fechada de `data-model.md` da `chat-gateway` os valores de `outcome` e escrever a tradução de cada um em `messages.ts`, sem inventar valor fora da lista
- [x] 5.2.3 Escrever os textos de estados do túnel, dos estados de token, dos motivos de bloqueio e dos estados vazios definidos em 1.2.1
- [x] 5.2.4 Rodar `npm test` em `desktop/`

### 5.3 Entrada "Compartilhamento" e container com abas `[A]`

Ref: FR-036, FR-037; plan.md `SharingView.svelte`; memória do projeto "Disposição estilo JetBrains"

- [x] 5.3.1 Escrever os testes (vermelhos) de que a entrada aparece na faixa de ícones e de que a área abre com a infraestrutura parada mostrando o motivo em português e o atalho ao painel de infraestrutura
- [x] 5.3.2 Acrescentar a entrada em `Sidebar.svelte` e o ícone em `desktop/src/lib/icons.ts`
- [x] 5.3.3 Criar `SharingView.svelte` com as abas Túnel / Tokens / Registros e o bloco da view em `App.svelte`
- [x] 5.3.4 Teste de que "Arquivos", "Projetos", "Configurações" e o painel de infraestrutura seguem utilizáveis com a infraestrutura parada (FR-037)
- [x] 5.3.5 Rodar `npm test` em `desktop/`

### 5.4 Painel do túnel, aviso de privacidade e assistente indisponível `[C]`

Ref: FR-001, FR-002, FR-004, FR-008, FR-011, FR-012, SC-002; research D12

- [x] 5.4.1 Escrever os testes (vermelhos) de que "Ligar túnel" abre o aviso com os pontos (i), (ii) e (iii) de FR-002, de que cancelar ou fechar o aviso não chama o comando, de que não existe opção de "não mostrar de novo" e de que só a confirmação envia `privacyNoticeConfirmed: true`
- [x] 5.4.2 Criar `PrivacyNoticeDialog.svelte` e `TunnelPanel.svelte` com os quatro estados em texto e o horário da última verificação, sem afirmar "acessível pela internet"
- [x] 5.4.3 Lembrete resumido do aviso com ações de desligar e cortar sempre que o estado "ligado" for exibido (FR-011)
- [x] 5.4.4 Campo opcional de endereço público rotulado "informado por você", sem verificação nem abertura (FR-008)
- [x] 5.4.5 Aviso de assistente indisponível lendo o comando existente `assistant_availability_get`, com atalho às configurações do assistente (FR-012)
- [x] 5.4.6 Rodar `npm test` em `desktop/`

### 5.5 Configuração inicial do túnel e guia estático `[A]`

Ref: FR-009, FR-010, US6; research D3; plan.md `sharing-guide.ts`

- [x] 5.5.1 Escrever os testes (vermelhos) de que o guia não faz chamada de rede, não abre o navegador, mostra endereços como texto copiável e traz a fonte e a data de cada passo
- [x] 5.5.2 Criar `desktop/src/lib/sharing-guide.ts` só com os fatos da tabela de research D3 (incluindo `http://gateway:8000` do README) e o passo final de "Rotate token" (texto da tarefa 1.4.2)
- [x] 5.5.3 Fluxo de indicar o arquivo (seletor nativo, validação, mostrar o caminho e nunca o conteúdo) e a volta ao passo de configuração quando o arquivo some (US6-4)
- [x] 5.5.4 Teste de que cada motivo de recusa de `TunnelConfig.status` tem mensagem própria em português
- [x] 5.5.5 Rodar `npm test` em `desktop/`

---

## FASE 6 - Interface: tokens, registros e corte

### 6.1 Formulário de emissão de token `[C]`

Ref: FR-018, FR-019, FR-023; US1-1, US1-3; data-model `IssueTokenInput`; resultado das tarefas 1.2.2 e 1.5.3

- [x] 6.1.1 Escrever os testes (vermelhos): campos obrigatórios, nenhum valor pré-preenchido em validade e teto, rótulo de 1 a 200 caracteres sem controle, projetos ativos sem repetição, teto no formato do contrato, e formulário mantido preenchido após recusa — Resolvido: desktop/tests/sharing-token-form.test.ts (vermelho visto: módulos ausentes); regras em `token-input.ts`
- [x] 6.1.2 Criar `TokenIssueForm.svelte` com a entrada de validade e de teto definida em 1.5.3 e o comportamento sem projeto ativo definido em 1.2.2 — Resolvido: `TokenIssueForm.svelte`; sem projeto ativo: texto de FR-041d, "Abrir Projetos", emissão desabilitada e nenhuma chamada; validade em `datetime-local` no fuso do sistema (mostrado), teto como texto
- [x] 6.1.3 Traduzir `validation_failed` citando só o nome do campo, sem fixar limites superiores no código (FR-019) — Resolvido: `token-errors.ts` (`issueRefusal`): cita só o nome do campo em português, sem repetir a mensagem da API nem fixar limite
- [x] 6.1.4 Teste de que o decimal enviado e exibido é a string do usuário/API, sem conversão numérica — Resolvido: teste de que vírgula vira ponto como texto e zeros à esquerda/direita são preservados; custo da API exibido como veio (6.3)
- [x] 6.1.5 Rodar `npm test` em `desktop/` — Resolvido: `npm test` verde

### 6.2 Janela de exibição única do valor do token `[C]`

Ref: FR-020, SC-004; US1-2; plan.md §Segurança; resultado da tarefa 1.1.3

- [x] 6.2.1 Escrever os testes (vermelhos): valor só no estado local do componente, ausente de store, `localStorage`, configurações e logs depois de fechar; aviso ao fechar sem ter copiado; texto da área de transferência conforme a decisão de 1.1.3 — Resolvido: desktop/tests/sharing-token-reveal.test.ts (vermelho visto: módulos ausentes)
- [x] 6.2.2 Criar `TokenRevealDialog.svelte` com ação de copiar via `navigator.clipboard.writeText` e advertência de que o valor não poderá ser visto de novo — Resolvido: `TokenRevealDialog.svelte`; o valor só vive no estado local do painel `TokensPanel` e da janela; o app não promete nem faz limpar a área de transferência (1.1.3)
- [x] 6.2.3 Comportamento de Esc, clique fora e botão de fechar conforme 1.2.3 — Resolvido: sem copiar, qualquer forma de fechar pede "Voltar e copiar" ou "Fechar sem copiar"; copiado, fecha direto (exceção de FR-042)
- [x] 6.2.4 Teste de busca (SC-004): o valor devolvido pelo servidor falso não aparece em nenhum artefato após o fluxo — Resolvido: teste de busca: o valor falso não está em store, DOM, localStorage, sessionStorage, configurações nem console após fechar
- [x] 6.2.5 Rodar `npm test` em `desktop/` — Resolvido: `npm test` verde

### 6.3 Lista de tokens, custo e revogação `[A]`

Ref: FR-021, FR-022, FR-023, FR-024; US1-4 a US1-7; resultados das tarefas 1.2.1, 1.3.1 e 1.5.4

- [x] 6.3.1 Escrever os testes (vermelhos): ordem do mais recente ao mais antigo, paginação que alcança todos conforme o mecanismo de 1.5.4, estado ativo/expirado/revogado em texto, motivo de bloqueio com a explicação de reabilitação, estado vazio, projeto indisponível sem nome inventado — Resolvido: desktop/tests/sharing-token-list.test.ts (vermelho visto: módulo ausente)
- [x] 6.3.2 Criar `TokenList.svelte` com custo calculado contra o teto, respostas sem custo calculado contra o limite, respostas de custo zero em modelo local quando o contrato as trouxer, e a nota de que o custo calculado não soma as sem custo — Resolvido: `TokenList.svelte` (+ `TokensPanel.svelte`); decimais da API como texto; motivo de bloqueio com a explicação; projeto indisponível com o id
- [x] 6.3.3 Revogar com confirmação, mostrando o estado atualizado e a quantidade de gerações encerradas devolvida pela API; revogar já revogado como sucesso sem efeito novo — Resolvido: confirmação via `SharingConfirmDialog.svelte` (Esc, clique fora e fechar = cancelar); resultado com as gerações devolvidas pela API; já revogado = sucesso sem efeito novo
- [x] 6.3.4 Aviso de devolução de orçamento na tela do token (FR-030) e expiração com o app aberto na próxima leitura — Resolvido: nota de devolução de orçamento na lista; estado de expiração só muda na leitura seguinte (a aba relê ao voltar e há "Atualizar lista")
- [x] 6.3.5 Rodar `npm test` em `desktop/` — Resolvido: `npm test` verde

### 6.4 Registro de acessos `[A]`

Ref: FR-025 a FR-027, SC-009; US4; plan.md `AccessRecords.svelte`; resultados das tarefas 1.2.1 e 1.3.1

- [x] 6.4.1 Escrever os testes (vermelhos) com fixture de 150 registros e um `outcome`/`source` desconhecidos: páginas de 100, tradução dos conhecidos, valor original dos desconhecidos, aviso do IP visível sem ação do usuário, estado vazio — Resolvido: desktop/tests/sharing-records.test.ts (vermelho visto: módulo ausente); fixture de 150 registros e valores desconhecidos
- [x] 6.4.2 Criar `AccessRecords.svelte` com data e hora, método, rota (modelo, texto puro), status, resultado traduzido, origem, repetições e canal — Resolvido: `AccessRecords.svelte` + `sharing-records.svelte.ts` (mesmo mecanismo de páginas de FR-044); aba Registros ligada a "Ver registros"
- [x] 6.4.3 Apagar registro com aviso de IP e de ação definitiva, confirmação e fechar sem escolher conforme 1.2.3; deixar claro que o token e o custo não mudam — Resolvido: apagar com aviso de IP, definitivo e "token e custo não mudam"; Esc/clique fora/fechar = cancelar
- [x] 6.4.4 Teste de que registros sem token reconhecido não são apresentados como alcançados (FR-026) — Resolvido: a tela só consulta registros de token conhecido e declara que os sem token reconhecido não aparecem nem são apagados
- [x] 6.4.5 Rodar `npm test` em `desktop/` — Resolvido: `npm test` verde

### 6.5 Corte de todo acesso externo na interface `[C]`

Ref: FR-007, FR-014 a FR-017; US3; resultados das tarefas 1.4.2 e 1.5.1 a 1.5.2

- [x] 6.5.1 Escrever os testes (vermelhos): alcançável de qualquer tela em no máximo dois passos conforme 1.5.1, confirmação curta que diz que a revogação não se desfaz, resultado por parte, e "já não havia acesso externo" no caso idempotente — Resolvido: desktop/tests/sharing-cut.test.ts (vermelho visto: módulos ausentes); dois passos pelo App (indicador + confirmar)
- [x] 6.5.2 Acrescentar o indicador textual "Acesso externo ligado" em `StatusBar.svelte`, com `role=status` e nunca só cor, levando ao corte (e o acesso com túnel desligado conforme 1.5.2) — Resolvido: indicador "Acesso externo ligado" em `StatusBar.svelte` (`role=status`, texto + ícone, só com túnel `on`); ação "Cortar todo acesso externo" no cabeçalho de `SharingView.svelte` em todas as abas (1.5.2, opção A); o `onCut` opcional de `TunnelPanel` fica sem uso para não duplicar o botão
- [x] 6.5.3 Criar `CutAccessDialog.svelte` com o resultado separado de túnel, tokens revogados e gerações encerradas, o que ficou por fazer, o comando manual e a nota de que o token do túnel da Cloudflare não é invalidado pelo corte (1.4.2) — Resolvido: `CutAccessDialog.svelte`: túnel, tokens e gerações por parte (números só da API), comando manual, orientação e nota do token da Cloudflare
- [x] 6.5.4 Teste de que um corte parcial nunca é marcado como completo e de que nada é religado automaticamente (FR-017) — Resolvido: corte parcial nunca marcado como completo (também se a bandeira vier verdadeira com parte falha); nada religado nem repetido sozinho
- [x] 6.5.5 Rodar `npm test` em `desktop/` — Resolvido: `npm test` verde

---

## FASE 7 - Interface: conversas externas, saída e configurações

### 7.1 Conversas externas na lista do assistente `[M]`

Ref: FR-028 a FR-030; US5; research D11; resultados das tarefas 1.2.1, 1.5.5 e 4.4

- [x] 7.1.1 Escrever os testes (vermelhos) com três conversas (`null`, id de token conhecido, id sem token): marca textual "externa" só nas duas últimas, rótulo só na conhecida, sem rótulo inventado — Resolvido: `desktop/tests/chat-external.test.ts` (vermelho visto, 13 de 17 falhavam): `null`, id conhecido e id sem token; marca "externa" só nas duas últimas, rótulo só na conhecida, sem rótulo nem id inventado
- [x] 7.1.2 Alterar `ConversationList.svelte` com a marca, o rótulo (cache da listagem de tokens) e o filtro todas / só do app / só externas / por token, com o alcance definido em 1.5.5 — Resolvido: `ConversationList.svelte`: marca textual `externa` + rótulo (cache de `SharingStore.loadAllLabels`, lido só com conversa externa na lista, sem laço em falha), filtro todas / só do app / só externas / por token (`ConversationListStore.originFilter`); com filtro ativo carrega as páginas restantes com andamento (`role=status`) e só então mostra o resultado; falha deixa aviso de resultado parcial
- [x] 7.1.3 Aviso de devolução de orçamento na confirmação de apagar em `AssistantView.svelte` (`ConfirmDialog` existente) — Resolvido: `AssistantView.svelte`: a confirmação de apagar conversa externa soma `tokenBudgetReturnNote` (FR-030); conversa do app não traz o aviso
- [x] 7.1.4 Estado vazio de "nenhuma conversa externa" conforme 1.2.1 — Resolvido: estado vazio "Nenhuma conversa externa." com "Mostrar todas" (textos de FR-041(c)); para "só do app" sem correspondência, "Nenhuma conversa do app."
- [x] 7.1.5 Rodar `npm test` em `desktop/` — Resolvido: `npm test` verde

### 7.2 Diálogo de saída com o túnel ligado `[A]`

Ref: FR-013; US2-8, US2-9; research D9; resultado da tarefa 1.2.3

- [x] 7.2.1 Escrever os testes (vermelhos): "Desligar e sair" com foco inicial, "Sair sem desligar", "Cancelar", texto de que saindo sem desligar o acesso externo continua ligado, falha com comando manual e "Tentar de novo"/"Sair assim mesmo" — Resolvido: `desktop/tests/sharing-exit.test.ts` (vermelho visto: módulo inexistente): foco inicial, três opções, texto de que o acesso continua ligado, falha com comando manual, "Tentar de novo"/"Sair assim mesmo"
- [x] 7.2.2 Criar `ExitTunnelDialog.svelte` e montá-lo sempre em `App.svelte`, registrando `sharing_exit_watch` ao montar — Resolvido: `ExitTunnelDialog.svelte`, montado sempre em `App.svelte` (fora de `{#if ready}`), registra `sharing_exit_watch` ao montar (falha ao registrar não quebra; o núcleo usa o diálogo nativo); andamento "Desligando o túnel…" até a próxima pergunta
- [x] 7.2.3 Comportamento de Esc, clique fora e botão de fechar conforme 1.2.3 — Resolvido: Esc, clique fora e botão de fechar enviam `cancel` nos dois tipos de pergunta; durante o desligamento não enviam nada; falha ao enviar mantém a pergunta aberta
- [x] 7.2.4 Rodar `npm test` em `desktop/` — Resolvido: `npm test` verde

### 7.3 Preferência de saída em Configurações `[M]`

Ref: FR-013(b); data-model `SharingSettings`

- [x] 7.3.1 Escrever os testes (vermelhos): padrão "perguntar a cada vez", guardar "sempre desligar e sair" ou "sair sem desligar", voltar a "perguntar", e a preferência vigente visível também na área "Compartilhamento" — Resolvido: `desktop/tests/sharing-exit-policy.test.ts` (vermelho visto): padrão "Perguntar a cada vez", guardar "Sempre desligar e sair" / "Sempre sair sem desligar", voltar a perguntar, e a linha da preferência vigente no painel do túnel (área "Compartilhamento")
- [x] 7.3.2 Acrescentar o controle em `SettingsView.svelte` usando `sharing_settings_get`/`sharing_settings_save` — Resolvido: `ExitPolicySetting.svelte` em `SettingsView.svelte` usando `sharing_settings_get`/`sharing_settings_save` via `SharingStore`; falha ao gravar mantém a preferência anterior
- [x] 7.3.3 Teste de que só o valor da preferência é persistido — Resolvido: o objeto enviado tem só `schemaVersion`, `exitPolicy` e `publicAddress` (o endereço público é devolvido como veio)
- [x] 7.3.4 Rodar `npm test` em `desktop/` — Resolvido: `npm test` verde

---

## FASE 8 - Testes, verificação e documentação

### 8.1 Testes de segurança e isolamento transversais `[C]`

Ref: SC-004, FR-024, FR-031; plan.md §Segurança; padrão `chat-display-security.test.ts`

- [x] 8.1.1 Teste de exibição com marcação em rótulo, rota, origem e endereço informado: sempre texto puro, sem `{@html}` (FR-024) — tests/sharing-security.test.ts: cargas hostis em rótulo, nome de projeto, rota, origem, endereço e caminho; sem elemento ativo, sem requisição, sem `{@html}`
- [x] 8.1.2 Teste de busca final (SC-004): valor de token do gateway, token do app e conteúdo do arquivo do token do túnel não aparecem em configurações, logs, mensagens de erro, relatórios nem fixtures — varredura de fonte, fixtures e docs por token do gateway (`a2m_gw_` + 43), token do túnel (`eyJ...`), token do app e credencial interna; nada encontrado; console e store sem o valor após emitir
- [x] 8.1.3 Teste de que o app só abre conexão em `127.0.0.1`, não contata Cloudflare nem endereço público e não envia telemetria (FR-031) — varredura de fonte (TS e Rust): sem fetch/XHR/WebSocket/beacon nem cliente HTTP próprio; única base do ApiClient é 127.0.0.1; nenhum host da Cloudflare
- [x] 8.1.4 Teste de que `convert`, `doctor`, `serve` e o worker não mudaram e de que a feature não alterou contratos, gateway nem compose (FR-038), rodando `uv run pytest` — `uv run pytest` verde (4868 passed, 246 skipped); `git diff` contra a base: nenhuma alteração em `src/`, `stack/` nem contratos de outras features (só as datas dos dois testes da tarefa 2.x)

### 8.2 Acessibilidade e teclado `[A]`

Ref: FR-036, SC-007; padrão de acessibilidade de `desktop-shell` e `desktop-stack-control`; resultado da tarefa 1.1.1

- [x] 8.2.1 Teste de operação integral pelo teclado de emitir, copiar, revogar, ligar, desligar, cortar, apagar registro e filtrar — tests/sharing-a11y.test.ts: controles nativos alcançáveis, formulário com envio por Enter, diálogos com foco preso, Esc e retorno do foco
- [x] 8.2.2 Teste de rótulos acessíveis em português, foco visível e região de anúncio para estado do túnel e resultado do corte — nomes em português, `:focus-visible` global de 2px, regiões `role=status` para o estado do túnel e o resultado do corte
- [x] 8.2.3 Teste de que cada estado (túnel, token, corte) tem texto equivalente à cor — rótulo por extenso para estado do túnel, do token (inclusive desconhecido) e de cada parte do corte
- [x] 8.2.4 Aplicar o critério de contraste conforme a decisão de 1.1.1: tokens de cor e contraste já usados no restante do app, sem limiar numérico próprio — tokens de cor do app (`var(--...)`) sem cor literal nem limiar próprio na área; contraste dos tokens já coberto por `chat-a11y.test.ts`

### 8.3 Integração opt-in com a API real `[A]`

Ref: quickstart cenário 10; FR-040; `tests/stack_isolation.py`

- [x] 8.3.1 Criar `desktop/src-tauri/tests/sharing_roundtrip.rs` atrás de `ARTIGO2MD_STACK=1` e `ARTIGO2MD_DB_TESTS=1`, em projeto Compose isolado `artigo2md-it-<hex>` e sem o perfil `tunnel` — `desktop/src-tauri/tests/sharing_roundtrip.rs` + `tests/test_sharing_desktop_roundtrip.py` (projeto isolado, sem perfil `tunnel`, removido ao final)
- [x] 8.3.2 Cobrir emitir, listar, revogar, revogar todos, ler e apagar registros, conferindo nomes de campo do contrato e o valor do token só na emissão — emitir, listar, revogar, revogar todos, ler e apagar registros contra a API real; chaves exatas do contrato; valor só na emissão. Passou
- [x] 8.3.3 Conferir com `--profile tunnel config` e um caminho de arquivo de teste com espaço que o `source` do bind sai igual ao caminho gravado (R2); se não sair, espaço passa a ser recusado com mensagem — `--profile tunnel config` com caminho com espaço: `source` do bind igual ao caminho gravado pelo app (R2 resolvido, espaço aceito); `COMPOSE_PROFILES=tunnel` faz o `cloudflared` entrar nos serviços (R7 confirmado)
- [x] 8.3.4 Confirmar que o teste nunca usa `stack/up.sh`/`down.sh` do repositório, a imagem `artigo2md-api:local` nem as portas 5432, 5672, 8778 e 15672 — o teste só usa o `IsolatedCompose` e a imagem de tag própria; recusa as portas do operador; guarda em `sharing-security.test.ts`

### 8.4 Gate completo de testes e qualidade `[A]`

Ref: Constitution IV; CLAUDE.md "Regras do projeto"; SC-008

- [x] 8.4.1 Rodar `uv run pytest` e conferir tudo verde sem Docker nem rede — `uv run pytest`: 4868 passed, 246 skipped
- [x] 8.4.2 Rodar `cargo test --locked` em `desktop/src-tauri` (com `~/.cargo/bin` no `PATH`) e conferir tudo verde — `cargo test --locked`: 903 passed na biblioteca, sem falha nos demais; clippy sem aviso no arquivo novo
- [x] 8.4.3 Rodar `npm test` em `desktop/` e conferir tudo verde — `npm test`: 63 arquivos, 1263 passed, 3 skipped
- [x] 8.4.4 Rodar typecheck e lint do app (scripts de `desktop/package.json`) e `cargo clippy` se já usado no projeto, corrigindo apenas o que a feature introduziu — `tsc --noEmit`: 1 erro restante, preexistente (`tests/chat-proposals.test.ts:344`, desktop-chat); corrigido `tests/infra.test.ts` (campo `tunnel` obrigatório introduzido por esta feature). Não há script de lint no `package.json` nem clippy no projeto
- [x] 8.4.5 Conferir que nenhum teste automatizado sobe o perfil `tunnel` real (SC-008) — testes do túnel usam um `docker` falso; roundtrip só com `config`; nenhum `up` do perfil `tunnel` fora do script falso

### 8.5 Conferência manual do operador `[A]`

Ref: quickstart cenários 1, 3, 5, 8 (passo 7) e 9; SC-001, SC-003; plan.md R3, R4, R5

- [!] 8.5.1 (adiada pelo operador (dec-077): conferência manual com conta Cloudflare real antes do merge) Operador: ligar o túnel com a conta Cloudflare real, conferir de fora que responde com token válido e deixa de responder ao desligar (cenário 3)
- [!] 8.5.2 (adiada pelo operador (dec-077): conferência manual com conta Cloudflare real antes do merge) Operador: "Parar infraestrutura" com o túnel ligado e conferir que o `down.sh` termina sem erro de rede `edge` e que não resta `cloudflared` (cenário 8, passo 7; R3)
- [!] 8.5.3 (adiada pelo operador (dec-077): conferência manual com conta Cloudflare real antes do merge) Operador: seguir o guia do zero, conferir os nomes de menu e a leitura do arquivo `0600` pelo contêiner e cronometrar emitir e copiar um token (cenário 9, SC-001; R4)
- [!] 8.5.4 (adiada pelo operador (dec-077): conferência manual com conta Cloudflare real antes do merge) Operador: medir o corte com a infraestrutura saudável (cenário 5, SC-003) e registrar ajustes dos tempos-limite em Decisão (R5)

### 8.6 Reconciliação da documentação `[M]`

Ref: spec.md "Delta Requirements" (reconciliação de docs); CLAUDE.md (mapa do repositório); docs/specs/desktop-stack-control, docs/specs/desktop-chat

- [x] 8.6.1 Refletir em `docs/specs/desktop-stack-control` a mudança de "Parar infraestrutura" (FR-006) e em `docs/specs/desktop-chat` a lista do assistente com conversas externas (FR-028, FR-029) — FR-043 em desktop-stack-control (spec e contrato de `stop_stack`) e FR-050 em desktop-chat (spec e `gateway_token_id` no modelo de dados), via `reconcile-docs`
- [x] 8.6.2 Atualizar `desktop/README.md` e o mapa do repositório do `CLAUDE.md` com o módulo `sharing/` e a área "Compartilhamento", se a mudança alterar o que lá está descrito — `desktop/README.md` ganhou a seção "Compartilhamento"; o mapa do `CLAUDE.md` não enumera módulos do núcleo Rust nem áreas do app, então não foi alterado
- [x] 8.6.3 Atualizar `data-model.md`, `contracts/` e `plan.md` onde a implementação tiver divergido de `[PROPOSTA]`, usando a skill `reconcile-docs` — `reconcile-docs` sobre desktop-sharing: marcas [PROPOSTA] confirmadas, mensagem de `tunnelTokenFileInvalid` e citações de linha corrigidas; tempos-limite 120 s e 30 s mantidos como [PROPOSTA] até a medição do operador (R5)
- [x] 8.6.4 Marcar o item `desktop-sharing` do roadmap conforme a convenção existente, se houver — não há convenção de marcação de conclusão no `docs/roadmap.md` (a tabela não tem coluna de status): nada a marcar

### 8.7 Resposta do operador ao block-004 (dec-077) `[A]`

Ref: spec.md FR-013(d); research.md Decision 9; dec-054, dec-077

- [x] 8.7 Saída do app com a sondagem do túnel falha ou ilegível: tratar como "possivelmente ligado" e perguntar, respeitando `exitPolicy` (teste vermelho primeiro) — `TunnelPresence` (`Running`/`Absent`/`Unconfirmed`) em `sharing/tunnel.rs` e `ops::tunnel_presence_now`; `ExitPrompt.kind = askUnconfirmed` (mesmos botões, texto próprio) no núcleo e em `ExitTunnelDialog`; segunda instância, runtime não pronto e repositório inválido seguem sem pergunta (outro caminho); spec FR-013(d), research D9, data-model, contrato e quickstart 8.5.bis reconciliados

---

## Matriz de Dependencias

```mermaid
flowchart TD
    F1[Fase 1 - Pendencias humanas e requisitos]
    F2[Fase 2 - Fundacao do nucleo Rust]
    F3[Fase 3 - Tunel no nucleo]
    F4[Fase 4 - Cliente do gateway e corte]
    F5[Fase 5 - Interface base, tunel e configuracao]
    F6[Fase 6 - Interface tokens, registros e corte]
    F7[Fase 7 - Interface conversas, saida e configuracoes]
    F8[Fase 8 - Testes, verificacao e documentacao]

    F1 --> F2
    F2 --> F3
    F3 --> F4
    F4 --> F5
    F5 --> F6
    F5 --> F7
    F6 --> F8
    F7 --> F8
```

## Resumo Quantitativo

| Fase | Tarefas | Subtarefas | Criticidade |
|------|---------|------------|-------------|
| 1 - Pendencias humanas e fechamento dos requisitos | 6 | 30 | A |
| 2 - Fundacao do nucleo Rust | 5 | 25 | A |
| 3 - Tunel no nucleo | 7 | 36 | C |
| 4 - Cliente do gateway e corte de acesso | 4 | 21 | C |
| 5 - Interface base, tunel e configuracao | 5 | 24 | C |
| 6 - Interface tokens, registros e corte | 5 | 25 | C |
| 7 - Interface conversas, saida e configuracoes | 3 | 13 | A |
| 8 - Testes, verificacao e documentacao | 7 | 26 | C |
| **Total** | **42** | **200** | - |

## Escopo Coberto

| Item | Descricao | Fase |
|------|-----------|------|
| REQ-GAPS | Gaps e ambiguidades dos checklists ux, api e security (CHK abertos `{auto}`) e pendencias `{humano}` | 1 |
| FR-009 | Validacao e registro do arquivo do token do tunel, sem ler conteudo | 2, 5 |
| FR-001, FR-003 | Estado do tunel lido do runtime, nunca ligado sozinho | 2, 3, 5 |
| FR-002, FR-004, FR-005, FR-011 | Aviso de privacidade a cada ligacao, pre-condicoes, idempotencia e lembrete | 3, 5 |
| FR-006 | "Parar infraestrutura" tambem desliga o tunel | 3 |
| FR-013 | Politica de saida com o tunel ligado e preferencia guardada | 3, 7 |
| FR-014 a FR-017 | Corte de todo acesso externo, partes independentes e idempotente | 4, 6 |
| FR-018 a FR-024 | Emitir, listar e revogar tokens; valor visivel uma unica vez; texto puro | 4, 6 |
| FR-025 a FR-027 | Registro de acessos, tradução dos resultados, aviso de IP e apagar | 4, 6 |
| FR-028 a FR-030 | Conversas externas: marca, filtro e aviso de devolucao de orcamento | 4, 7 |
| FR-007, FR-036, FR-037 | Indicador na barra de status, entrada propria na faixa de icones, acessibilidade, area abre sem infraestrutura | 5, 6, 8 |
| FR-008, FR-010, FR-012 | Endereco informado pelo usuario, guia estatico com fontes oficiais, aviso de assistente indisponivel | 5 |
| FR-041, FR-042 | Estados vazios com texto e acao; fechar dialogo sem escolher equivale a cancelar | 5, 6, 7, 8 |
| FR-043 | Recusa de iniciar a infraestrutura e de ligar o tunel com `COMPOSE_PROFILES` no `.env`, condicionada a verificacao da tarefa 3.5 | 3 |
| FR-044 | Mecanismo unico de paginacao ("Carregar mais", fim por pagina curta, dedup por `id`) | 5, 6, 7 |
| FR-031 a FR-035, FR-038 a FR-040 | So loopback, uma operacao por vez, portugues, sem alterar gateway/compose/contratos, sem dependencia nova, testes sem Docker/rede/conta | 2, 3, 4, 8 |
| SC-001 a SC-009 | Criterios de sucesso, com os manuais atribuidos ao operador | 8 |
| Tier de entrega | Nao informado na invocacao (`/feature-00c` nao propaga o tier): backlog gerado completo; nenhuma fase de infra de producao existe nesta feature | - |

## Escopo Excluido

| Item | Descricao | Motivo |
|------|-----------|--------|
| EX-001 | Alterar gateway, contratos ou compose da `chat-gateway` | FR-038: fora desta feature; lacuna vira pendencia ou bloqueio |
| EX-002 | Editar token ja emitido | O contrato nao tem rota de edicao (Lacunas conhecidas) |
| EX-003 | Listar ou apagar registros de acesso sem token reconhecido | O contrato nao os lista nem os apaga; exigiria rota nova na `chat-gateway` |
| EX-004 | Editar limites de requisicoes, geracoes simultaneas e origens de navegador | Fora de escopo da spec |
| EX-005 | Criar ou gerenciar conta, tunel e endereco publico na Cloudflare; abrir ou testar o endereco publico a partir do app | Fora de escopo; FR-008 e FR-031 |
| EX-006 | Contas, login e multiusuario | Tokens nao sao contas (briefing, "Fora de Escopo") |
| EX-007 | Tratar encerramento forcado do app (kill, queda de energia, falha do processo) | Decisao do operador, FR-013(d) |
| EX-008 | Resolver por tarefa os itens `{humano}` do checklist | Exigem decisao do dono do produto; ficam em 1.1 como bloqueio |
| EX-009 | Instalar dependencias do ambiente de testes do worktree | Decisao do operador; nao faz parte deste backlog |

## FASE 9 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 9.1 Recusas `app_token_invalid` e `assistant_not_configured` sem próximo passo nas telas do compartilhamento `[C]`

Ref: FR-032 · tipo: `contradicts` · severidade: `HIGH`

FR-032 pede que as recusas da API (`app_token_invalid`, `assistant_not_configured`, ...) cheguem com mensagem em português e próximo passo. O núcleo (`desktop/src-tauri/src/api_client/gateway.rs`, `gateway_message`) monta essas mensagens, mas as telas do compartilhamento as formatam com `describeError` (`desktop/src/lib/api-errors.ts`), cuja lista `KNOWN_API_CODES` não tem esses dois códigos, e caem em `messages.apiGenericError` (sem próximo passo). Afeta `desktop/src/lib/token-errors.ts` (`issueRefusal`), `TokenList.svelte`, `AccessRecords.svelte` e `CutAccessDialog.svelte`.

- [x] 9.1.1 Corrigir `desktop/src/lib/token-errors.ts` conforme FR-032: tradutor de erros do compartilhamento que preserva a mensagem do núcleo para `app_token_invalid` e `assistant_not_configured`, usado nas telas do compartilhamento (teste vermelho primeiro) — Resolvido: `token-errors.ts` ganhou `describeSharingError` (repete a mensagem do núcleo para `app_token_invalid` e `assistant_not_configured`; vazia cai no genérico; o resto segue `describeError`), usado por `issueRefusal`, `TokenList`, `AccessRecords` e `CutAccessDialog`; testes em `tests/sharing-convergence.test.ts`

<!-- converge-key: ff6bd96d2306 -->

### 9.2 Lembrete do túnel ligado sem a ação "Cortar todo acesso externo" `[C]`

Ref: FR-011 · tipo: `partial` · severidade: `HIGH`

FR-011 pede, com o estado "ligado", o lembrete do aviso de privacidade com a ação de desligar e a de cortar tudo. `TunnelPanel.svelte` só desenha o botão de corte quando recebe `onCut`, e `desktop/src/components/SharingView.svelte` monta `<TunnelPanel ...>` sem repassar `onCut`.

- [x] 9.2.1 Implementar em `desktop/src/components/SharingView.svelte` conforme FR-011: repassar `onCut` ao `TunnelPanel` (teste vermelho primeiro, montando `SharingView`) — Resolvido: `SharingView.svelte` repassa `onCut` ao `TunnelPanel`; o lembrete do túnel ligado mostra "Cortar todo acesso externo" e pede o corte (teste montando `SharingView`; supersede dec-064, dec-083)

<!-- converge-key: 4d5da6bd7146 -->

### 9.3 Texto da parte "túnel" recusada no corte atribui a recusa só ao túnel `[C]`

Ref: FR-033 · tipo: `contradicts` · severidade: `HIGH`

FR-033 manda relatar a parte "desligar o túnel" recusada no corte como "outra operação em andamento; tente de novo". O núcleo devolve `busy` para qualquer operação de ciclo de vida em andamento ou outra instância (`desktop/src-tauri/src/sharing/cut.rs`, `OperationInProgress | AnotherInstance`), mas `cutTunnelBusy` em `desktop/src/lib/messages.ts` diz "Outra operação do túnel estava em andamento".

- [x] 9.3.1 Corrigir `cutTunnelBusy` em `desktop/src/lib/messages.ts` conforme FR-033: "outra operação em andamento", sem restringir ao túnel (teste vermelho primeiro) — Resolvido: `cutTunnelBusy` agora diz "Outra operação em andamento impediu desligar o túnel, então ele não foi alterado. Tente de novo quando ela terminar." (sem atribuir a recusa só ao túnel)

<!-- converge-key: bd1816402a17 -->

### 9.4 Corte em andamento sem a etapa atual de cada parte `[C]`

Ref: FR-034 · tipo: `partial` · severidade: `HIGH`

FR-034 pede que operações longas mostrem a etapa atual, e `contracts/tauri-commands.md` diz que no corte "a interface mostra a etapa atual de cada parte". `desktop/src/components/CutAccessDialog.svelte` mostra só `messages.cutRunning` durante o corte, sem a etapa da parte do túnel (operação `cutAccess` em `InfraSnapshot.operations`) nem a da revogação dos tokens.

- [x] 9.4.1 Implementar em `desktop/src/components/CutAccessDialog.svelte` conforme FR-034: durante o corte, uma linha por parte (túnel com a etapa da operação `cutAccess` do retrato da infraestrutura; tokens em revogação), recebendo o retrato pelo `App.svelte` (teste vermelho primeiro) — Resolvido: `CutAccessDialog` recebe `snapshot` (via `App.svelte`) e, durante o corte, mostra uma linha por parte: túnel com a etapa da operação `cutAccess` (ou "Aguardando o início da operação…" enquanto o retrato não a traz; nenhuma etapa inventada) e tokens "Revogando os tokens e encerrando as gerações em andamento…"

<!-- converge-key: afa2b53fb3ed -->

### 9.5 [Revisar] `ApiClient::list_all_gateway_tokens` sem uso em produção `[M]`

Ref: task 4.1.2 · tipo: `unrequested` · severidade: `LOW`

`desktop/src-tauri/src/api_client/gateway.rs` tem `list_all_gateway_tokens`, chamada só pelos testes Rust; nenhum comando nem caminho de produção a usa (o carregamento completo dos rótulos é feito em TypeScript, `sharing.svelte.ts`, `loadAllLabels`). Ela ainda tem uma regra de parada própria (`added == 0`) que FR-044 não descreve.

- [x] 9.5.1 Revisar `desktop/src-tauri/src/api_client/gateway.rs` (`list_all_gateway_tokens`): decidir manter, documentar retroativamente ou remover — Resolvido: decisão: manter, documentada retroativamente no doc comment de `list_all_gateway_tokens` (sem chamador em produção; equivalente do núcleo de `SharingStore.loadAllLabels`, coberto pelos testes de FR-044; a guarda "página cheia sem item novo" é defensiva e fica registrada); nenhum helper é removido (`is_last_page`/`append_unique` são o mecanismo único de FR-044)

<!-- converge-key: 3cc6182b8068 -->

## FASE 10 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 10.1 Estado do túnel mostrado como "desligado" antes da primeira verificação `[C]`

Ref: FR-001 · tipo: `partial` · severidade: `MEDIUM`

FR-001 manda ler o estado do túnel da situação real "a cada abertura do app", "nunca presumido". Antes da primeira rodada de verificação, o núcleo devolve o retrato inicial (`desktop/src-tauri/src/stack/mod.rs`, `initial_snapshot`, com `runtime.checkedAt` vazio "para a interface mostrar 'verificando'") e o túnel nele vem de `sharing::evaluate(false, ...)`, isto é, `off`. `TunnelPanel.svelte` e o cabeçalho de `SharingView.svelte` só mostram `messages.sharingInfraChecking` quando `snapshot`/`tunnel` é `null`; com o retrato inicial exibem "desligado" (com "ainda não verificado"), afirmando um estado que ainda não foi lido — justamente o caso de reabrir o app com o túnel deixado ligado (US2, cenário 5). O caso "runtime verificado e fora do ar" (`runtime.checkedAt` preenchido) continua sendo dedução legítima (`off` com `runtimeUnavailable`, research D2) e não muda.

- [x] 10.1.1 Implementar em `desktop/src/components/TunnelPanel.svelte` e `desktop/src/components/SharingView.svelte` conforme FR-001: com `snapshot.runtime.checkedAt === ""` (retrato inicial, ainda não verificado), tratar o túnel como não lido (mesmo ramo de `tunnel === null`: "verificando", sem pílula de estado e sem ações de ligar), sem alterar o núcleo Rust (teste vermelho primeiro, montando os dois componentes com o retrato inicial)

<!-- converge-key: 01083e08a07e -->
