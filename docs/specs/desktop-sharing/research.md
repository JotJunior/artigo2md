# Research: desktop-sharing

**Feature**: `desktop-sharing` | **Date**: 2026-12-09 | **Spec**: [spec.md](./spec.md)

Fontes consultadas nesta etapa: código de `desktop/` (mapeamento de 2026-12-09, caminhos e linhas citados abaixo),
`stack/compose.yaml`, `stack/up.sh`, `stack/down.sh`, `stack/.env.example`, `README.md` (seção "Gateway externo do chat"),
contratos de `docs/specs/chat-gateway/contracts/`, `docs/specs/chat-engine/contracts/chat-http.md`,
`docs/specs/llm-providers/contracts/assistant-http.md`, planos e contratos de `desktop-stack-control` e `desktop-chat`, e
documentação oficial da Cloudflare e do Docker (URLs e datas na Decision 3 e na Decision 2). Nenhum eixo estrutural (linguagem,
stack, arquitetura, persistência principal, ambiente-alvo, tier) é decidido aqui: a feature usa a stack já ratificada do app
(Tauri 2 + Rust + Svelte 5, `docs/specs/desktop-shell/plan.md`) e os arquivos de configuração que o app já mantém.

## Decision 1: Onde mora a lógica do compartilhamento

**Decision**: Todo processo externo (Docker Compose) e toda chamada à API saem do núcleo Rust, num módulo novo
`desktop/src-tauri/src/sharing/` e num submódulo novo `desktop/src-tauri/src/api_client/gateway.rs`. A webview só chama comandos
Tauri por um módulo TS novo `desktop/src/lib/sharing.ts` (mesmo padrão `call<T>` de `desktop/src/lib/chat.ts`).

**Rationale**: é a regra já vigente do app: só o Rust fala com a API, por `reqwest` (`desktop/src-tauri/src/api_client.rs:96`,
`ApiClient::new`, base `http://127.0.0.1:{port}`, sem proxy e sem redirecionamento) e só o Rust executa processos
(`desktop/src-tauri/src/stack/exec.rs:326`, `run`; `:526`, `run_collect`). O token do app é lido só pelo núcleo
(`desktop/src-tauri/src/stack/config.rs:138`, `api_port_and_token`) e nunca chega à webview
(`docs/specs/desktop-chat/contracts/tauri-commands.md`, "Regras do núcleo"). Manter isso cumpre FR-031 e FR-032 sem mudar CSP nem
capabilities (`desktop/src-tauri/capabilities/default.json`, `"permissions": []`).

**Alternatives considered**: `fetch` na webview para a API (rejeitado: exporia o token do app à webview e exigiria mudar CSP);
`tauri-plugin-shell` para o Compose (rejeitado: dependência nova e capability nova, sem ganho sobre `stack/exec.rs`).

## Decision 2: Critério de "desligado", "ligando", "ligado" e "com problema" (Lacuna "Conectividade real")

**Decision**: O estado vem só do que o Compose reporta sobre os contêineres `cloudflared` e `gateway` do projeto, numa sondagem
`docker --context=<c> compose --project-directory <repo>/stack --env-file <repo>/stack/.env -f <repo>/stack/compose.yaml --profile tunnel ps --all --format json`
(JSON Lines; campos usados: `Service`, `State`, `Health`), feita a cada rodada do temporizador existente (2 s,
`desktop/src-tauri/src/stack/mod.rs:634`, `spawn_timer`) quando o runtime está `ready` e o repositório está ok.

| Estado mostrado | Regra | Fonte |
|-----------------|-------|-------|
| `starting` ("ligando") | uma operação "Ligar túnel" do próprio app está em andamento | estado da operação no núcleo (não vem do Compose) |
| `on` ("ligado") | `cloudflared` com `State = running` **e** `gateway` com `State = running` e `Health = healthy` | `cloudflared` não tem `healthcheck` (`stack/compose.yaml:188-210`), então só `State` vale para ele; `running`/`healthy` como critério de serviço ok é a mesma regra de `stack/up.sh:344-346` |
| `problem` ("com problema") | `cloudflared` em `restarting`, `paused`, `dead`, `created` ou `removing`; ou `cloudflared` `running` com o `gateway` fora de `running`+`healthy`; ou a sondagem falhou (saída de erro, tempo esgotado ou JSON ilegível) com o runtime `ready` | valores de estado: Docker, `docker compose ps --status` ("Values: [paused \| restarting \| removing \| running \| dead \| created \| exited]", https://docs.docker.com/reference/cli/docker/compose/ps/, lida em 2026-12-09) |
| `off` ("desligado") | sem contêiner `cloudflared` no projeto, ou `cloudflared` em `exited`; ou runtime diferente de `ready` (sem daemon nenhum contêiner roda) | idem |

O app **nunca** afirma "acessível pela internet": o texto de `on` é "Túnel ligado (contêiner em execução)". Nenhuma fonte do
repositório expõe a conexão do `cloudflared` com a borda (spec, Lacunas); a métrica/prontidão interna do `cloudflared` não é usada
porque exigiria contato com o contêiner fora do Compose e não tem fonte no repositório.

`exited` é sempre "desligado", mesmo após uma falha: distinguir parada pedida de queda exigiria o `ExitCode` do `cloudflared`
após `SIGTERM`, que não foi observado nem documentado. A falha de uma subida pedida pelo app aparece como resultado da operação
"Ligar túnel" (mensagem em português + sugestão de ver os registros, no mesmo formato de `stack/up.sh:352`:
`docker compose -p artigo2md logs cloudflared`), não como estado persistente.

**Ponto a validar na implementação**: (a) se `ps --all` lista o contêiner de um serviço de perfil com e sem `--profile tunnel`
(a doc de perfis não diz, https://docs.docker.com/compose/how-tos/profiles/); usa-se sempre `--profile tunnel` no `ps`; (b) a
forma exata das linhas JSON (`--format json` é documentado como JSON Lines com as chaves `Service`, `State`, `Health` no exemplo da
página do `compose ps`, mas a página é inconsistente quanto a templates). A tarefa de implementação captura a saída real num
projeto Compose isolado (sem subir o perfil `tunnel` de verdade: um serviço de teste sem perfil basta para o formato) e grava a
fixture em `desktop/src-tauri/src/sharing/fixtures/`; o parser ignora chaves desconhecidas e trata linha ilegível como falha de
sondagem (`problem`), nunca como `on`.

**Alternatives considered**: `ps --status running --services` como em `health.rs:377` (rejeitado: não distingue `restarting`
nem traz a saúde do `gateway`); modelo de quatro estados de `desktop-stack-control` com sondagem TCP (rejeitado: o `gateway` e o
`cloudflared` não publicam porta, `stack/compose.yaml:131-165, 188-210`).

## Decision 3: Fonte oficial do guia de configuração do túnel (FR-010)

**Decision**: O guia (`desktop/src/lib/sharing-guide.ts`, conteúdo estático, sem rede) usa só os fatos abaixo, cada passo com a
URL oficial como texto copiável e a data de atualização da página. Páginas lidas em 2026-12-09 (HTTP 200):

| Fato usado no guia | Fonte (developers.cloudflare.com) | dateModified |
|--------------------|-----------------------------------|--------------|
| Criar túnel: "Networking" > "Tunnels" > "Create a tunnel"; dar um nome ao túnel | `/cloudflare-one/connections/connect-networks/get-started/create-remote-tunnel/` | 2026-06-23 |
| Ver o token: "Networking" > "Tunnels" > selecionar o túnel > aba "Overview" > cartão "Tunnel token" (mascarado por padrão; começa com `eyJ`); "Anyone with access to the token will be able to run the tunnel."; rotação em "Rotate token" | `/cloudflare-one/connections/connect-networks/configure-tunnels/remote-tunnel-permissions/` | 2026-12-03 |
| Publicar: aba "Routes" > "Add route" > "Published application"; subdomínio, "Domain" (lista), caminho opcional, "Service URL" | `/cloudflare-one/connections/connect-networks/get-started/create-remote-tunnel/` | 2026-06-23 |
| É preciso ter um site (domínio) na Cloudflare antes de publicar ("you must add a website to Cloudflare") | idem | 2026-06-23 |
| Publicar não exige plano pago do Access; qualquer pessoa na internet alcança o endereço publicado | `/cloudflare-one/connections/connect-networks/routing-to-tunnel/` e create-remote-tunnel | 2026-10-15 / 2026-06-23 |
| `--token-file`/`TUNNEL_TOKEN_FILE` exige `cloudflared` 2025.4.0 ou posterior | `/cloudflare-one/connections/connect-networks/configure-tunnels/cloudflared-parameters/run-parameters/` | 2026-04-17 |

O valor do campo "Service URL" vem do repositório, não da Cloudflare: `http://gateway:8000` (`README.md`, seção "Gateway externo
do chat"; `stack/compose.yaml:170-171`). O `cloudflared` da stack é `2026.12.0` (`stack/compose.yaml:173-177, 189`), acima do mínimo
de `TUNNEL_TOKEN_FILE`.

O guia instrui: criar o túnel, **não** executar o comando de instalação que o painel oferece (o `cloudflared` roda no contêiner da
stack), copiar o token do cartão "Tunnel token", salvá-lo num arquivo fora da pasta do repositório, indicar o arquivo no app,
ligar o túnel e então adicionar a rota publicada com `http://gateway:8000`. Um passo final, com a mesma fonte
(remote-tunnel-permissions), explica que quem tem o token do túnel pode rodá-lo e que, na suspeita de vazamento, o token se troca em
"Rotate token" (desconectando as réplicas existentes) e o arquivo indicado no app é atualizado.

**Ponto a validar (manual, operador)**: a página de criação diz para esperar o conector conectar antes de "Continue"; não está
documentado se o assistente de criação permite sair sem conectar. O roteiro manual do quickstart (cenário 9) confere a ordem real
dos passos; se divergir, o texto do guia é ajustado antes do merge. O guia **não** afirma o que a Cloudflare vê do tráfego a partir
dessas páginas (nenhuma delas trata disso); o aviso de privacidade vem da constitution e do roadmap (FR-002).

**Alternatives considered**: link clicável para a doc (rejeitado: FR-010 proíbe abrir o navegador e FR-031 proíbe contato externo);
guia sem fonte (rejeitado: Princípio V).

## Decision 4: Comandos do Compose para ligar e desligar

**Decision**: Os dois comandos são os do `README.md` (seção "Gateway externo do chat"), executados com o prefixo do app
(`desktop/src-tauri/src/stack/runtime.rs:382`, `DockerEnv::compose_spec`):

- Ligar: `… --profile tunnel up --detach cloudflared`
- Desligar: `… --profile tunnel stop cloudflared` (também em `stack/compose.yaml:186`, comentário "Desligar")

Sem `--wait` nem `--no-deps` (não estão na fonte do repositório). Antes de ligar, o núcleo confere (FR-004): runtime `ready`,
`gateway` `running`+`healthy` pela sondagem da Decision 2 e arquivo do token válido (Decision 6); falha ⇒ recusa sem executar nada.
Depois do `up`, a operação espera até 15 s `[PROPOSTA — a validar na implementação]` a sondagem ver `cloudflared` `running`; se o
contêiner sair antes, a operação falha (Decision 2). Idempotência (FR-005): `cloudflared` já `running` ⇒ "já estava ligado" sem
executar; já parado/ausente ⇒ "já estava desligado" sem executar.

**Rationale**: comandos documentados e já conferidos na `chat-gateway`; nada novo no compose (FR-038). A doc do Docker confirma que
`stop` "Stops running containers without removing them" (https://docs.docker.com/reference/cli/docker/compose/stop/).

**Alternatives considered**: `down cloudflared` (a doc de perfis o cita, mas remove o contêiner e não está no README); `rm`.

## Decision 5: Texto do comando manual de desligar (FR-013c, US3 cenário 3)

**Decision**: Quando o app não consegue desligar, mostra (texto copiável, nunca executado pelo app):

```
docker --context '<contexto>' compose --project-directory '<repo>/stack' --env-file '<repo>/stack/.env' -f '<repo>/stack/compose.yaml' --profile tunnel stop cloudflared
```

`<repo>` é `StackSettings.repo_path` (`desktop/src-tauri/src/stack/stack_settings.rs:73`) e `<contexto>` é o contexto Docker em uso
pelo app (`DockerEnv.context`, `runtime.rs:346`). Cada valor vai entre aspas simples POSIX, com `'` interno escrito como `'\''`.
Sem contexto conhecido (runtime indisponível), o trecho `--context '<contexto>'` é omitido. O texto é derivado da forma relativa do
`README.md` (`docker compose --project-directory stack --env-file stack/.env -f stack/compose.yaml … --profile tunnel stop cloudflared`)
com os caminhos absolutos, para funcionar de qualquer pasta.

**Rationale**: FR-013(c) pede o texto a partir dessas fontes; a forma absoluta evita depender da pasta atual do terminal.

## Decision 6: Onde o caminho do arquivo do token fica registrado (FR-009, US6)

**Decision**: O caminho vai para a chave `ARTIGO2MD_TUNNEL_TOKEN_FILE` de `<repo>/stack/.env`, pelo editor que já preserva as demais
linhas byte a byte e mantém o modo `0600` (`desktop/src-tauri/src/stack/env_file.rs:535`, `edit`; estende-se `EnvEdits`, `:483`,
com `tunnel_token_file: Option<String>`). É a fonte única: o Compose a lê (`stack/compose.yaml:201`) e o terminal também
(`stack/.env.example:58-62`, README: "aponte `ARTIGO2MD_TUNNEL_TOKEN_FILE` (no `stack/.env`)").

Validação, toda no núcleo, antes de gravar e de novo antes de cada "Ligar" (US6 cenário 4): caminho absoluto; `symlink_metadata`
de arquivo comum (link recusado); tamanho > 0 pelo `metadata` (nenhum byte do conteúdo é lido); abertura para leitura bem-sucedida
e fechada sem ler; fora da pasta do repositório e de seus ancestrais (reuso de `stack/data_dir.rs:91`, `is_forbidden`, com o repo);
sem caractere de controle, `$`, aspas, `#` nem espaço nas pontas (o formato do `.env` não os comporta com segurança; mesma família de
regras de `stack/up.sh`). Arquivo com permissão de leitura para grupo/outros gera aviso (não recusa) `[PROPOSTA]`.

**Ponto a validar na implementação**: caminho com espaço interno (comum em macOS). O teste opt-in (`ARTIGO2MD_STACK=1`) roda
`… --profile tunnel config` (resolve a interpolação sem subir nada) num projeto Compose isolado e confere que o `source` do bind
sai igual ao caminho gravado; se não sair, espaço passa a ser recusado com mensagem. Não verificado nesta etapa: se o usuário do
processo do `cloudflared` no contêiner consegue ler um arquivo `0600` do macOS montado pelo Docker Desktop (conferência manual,
quickstart cenário 9).

**Alternatives considered**: guardar o caminho em `stack-settings.json` e passá-lo como variável de ambiente ao `docker compose`
(rejeitado: duas fontes e o terminal deixaria de ver o valor); copiar o arquivo para dentro do app (rejeitado: FR-009).

## Decision 7: Configurações novas do app (FR-008, FR-013b)

**Decision**: Arquivo novo `sharing-settings.json` em `app_config_dir`, no padrão de `stack-settings.json` (modo `0600`, gravação
atômica, `schema_version` 1, camelCase, `deny_unknown_fields`, `#[serde(default)]` nos campos): `exitPolicy`
(`"ask" | "stopAndExit" | "exitWithoutStopping"`, padrão `"ask"`) e `publicAddress` (texto opcional, só para exibição e cópia).

**Rationale**: arquivo separado não altera o esquema de `stack-settings.json` (um campo novo lá quebraria a leitura de arquivos
antigos por `deny_unknown_fields`, `stack_settings.rs:73`, ou exigiria migração) e mantém a feature isolada.

## Decision 8: Uma operação de ciclo de vida por vez (FR-033)

**Decision**: Novos `OperationKind` `StartTunnel`, `StopTunnel` e `CutAccess` em `desktop/src-tauri/src/stack/instance_lock.rs:102`,
todos no mesmo sinalizador de pilha do `InstanceGate::begin` (`:166`). Uma segunda instância já fica somente leitura pelo `flock` de
`lifecycle.lock` (`:67`), então recebe `AnotherInstance`. Gestão de tokens (emitir, listar, revogar um, registros) **não** é
operação de ciclo de vida e não passa pelo gate.

O corte (US3) passa pelo gate só na parte do túnel: se o gate estiver ocupado, a parte "desligar túnel" é relatada como não feita
("outra operação em andamento; tente de novo") e a revogação de todos os tokens **é tentada assim mesmo**, porque FR-015 exige partes
independentes e revogar não é ciclo de vida. Decisão do agente sustentada por FR-014/FR-015 (operacional, não estrutural).

## Decision 9: Saída do app com o túnel ligado (FR-013)

**Decision**: `intercept_close` (`desktop/src-tauri/src/lib.rs:63`) ganha uma etapa anterior à atual: se uma sondagem fresca
(Decision 2) mostra `cloudflared` `running`, o fechamento é suspenso e:

- `exitPolicy = "ask"`: o núcleo envia um `ExitPrompt` pelo canal que a interface registrou ao montar (`sharing_exit_watch`, com
  `tauri::ipc::Channel`, mesmo padrão do comando `watch_drag_drop` com `Channel<DragDropSignal>`,
  `desktop/src-tauri/src/selection.rs:235`); a interface abre o diálogo "Desligar e sair" (foco inicial) /
  "Sair sem desligar" / "Cancelar" e responde por `sharing_exit_decide`.
- `"stopAndExit"`: desliga sem perguntar; falha ⇒ `ExitPrompt` de falha (comando manual da Decision 5, "Tentar de novo" / "Sair assim
  mesmo").
- `"exitWithoutStopping"`: segue o fechamento atual.

Depois da decisão, o fluxo existente (`ops::close_work_pending` → `ops::shutdown_for_close`, `lib.rs:69-93`) continua igual. Sem canal
registrado (interface ainda não montou), o núcleo usa o diálogo nativo já usado pelo app (`tauri-plugin-dialog`,
`MessageDialogButtons::OkCancelCustom`, `desktop/src-tauri/src/commands.rs` ~590) com "Desligar e sair" / "Sair sem desligar".
Implementação (tarefa 3.6): o diálogo nativo usa `MessageDialogButtons::YesNoCancelCustom` (três botões: "Desligar e sair" /
"Sair sem desligar" / "Cancelar"; na falha, "Tentar de novo" / "Sair assim mesmo" / "Cancelar"), porque `OkCancelCustom` não
representa as três escolhas de FR-013(a) e fechar o diálogo precisa resultar em "Cancelar" (FR-042). Também por isso a saída
da segunda instância (somente leitura, sem como desligar) segue o fechamento existente sem pergunta.
Encerramento forçado não é tratado (FR-013d).
Sondagem sem confirmação (dec-054, resposta do operador em dec-077): `ops::tunnel_presence_now` devolve `Running`, `Absent` ou
`Unconfirmed`. `Unconfirmed` é só a falha de sondagem (`probeFailed`: `compose ps` com erro, tempo esgotado ou JSON ilegível) com o
runtime pronto; vale "possivelmente ligado", e o fechamento suspende como com `Running`: `ask` abre o `ExitPrompt` de `kind`
`askUnconfirmed` (mesmos botões, texto que diz que o estado não pôde ser confirmado), `stopAndExit` tenta desligar e
`exitWithoutStopping` sai. A segunda instância (somente leitura, sem como desligar, toda operação recusada) e a saída sem runtime
pronto ou sem repositório válido são outro caminho: seguem como `Absent`, sem pergunta.

**Rationale**: não há `Emitter` no app (mapeamento de 2026-12-09); `Channel` é o padrão existente de núcleo → interface.

## Decision 10: "Parar infraestrutura" com o túnel ligado (FR-006, SC-005)

**Decision**: `lifecycle::stop_stack` (`desktop/src-tauri/src/stack/lifecycle.rs:321`) executa, antes do `down.sh` e sob a mesma
operação `StopStack`, o "Desligar" da Decision 4 quando a sondagem mostra `cloudflared` em qualquer estado diferente de
ausente/`exited`. Falha ⇒ a parada é interrompida antes do `down.sh` com `TunnelStopFailed` e o comando manual (o `down.sh` não
derruba o `cloudflared` e deixaria o túnel órfão). O atalho "já estava parado" (`running_services` vazio) passa a considerar também
o `cloudflared`.

**Ponto a validar na implementação**: se o `down.sh` (sem o perfil) remove a rede `edge` com um contêiner `cloudflared` parado
anexado. Como nenhum teste automatizado pode criar o contêiner do perfil `tunnel` (FR-040), a verificação é do operador no
roteiro manual (quickstart, cenário 8, passo 7); se falhar, a correção (por exemplo remover o contêiner parado depois do `stop`)
só entra com fonte conferida na implementação.

## Decision 11: Conversas externas (FR-028 a FR-030)

**Decision**: `gateway_token_id: Option<i64>` entra em `Conversation` do Rust (`desktop/src-tauri/src/chat/types.rs:33`) e do TS
(`desktop/src/lib/chat.ts:25`), passado adiante sem transformação. O rótulo vem da listagem de tokens (todas as páginas, cache em
memória da área); id sem token correspondente ⇒ marca "externa" sem rótulo. O filtro (todas / só do app / só externas / por token)
é feito na interface, porque `GET /v1/conversations` não tem parâmetro de filtro por token
(`src/artigo2md/api/routes/conversations.py:130-132`: só `project_id`, `limit`, `offset`); **sobre todas as conversas, não só as já carregadas** (FR-029; Decision 14, item 5): ao ativar um filtro diferente de "todas" a interface carrega as páginas restantes (100 em 100, até página curta ou vazia, deduplicando por `id`, como `desktop/src/lib/chat-list.svelte.ts`) com texto de andamento e só então aplica o filtro. O aviso de "devolve orçamento" entra na
confirmação existente de apagar (`desktop/src/components/AssistantView.svelte:225,273`, `ConfirmDialog`).

## Decision 12: Disponibilidade do assistente (FR-012)

**Decision**: reusar o comando existente `assistant_availability_get` (`lib.rs`, registro de `chat::commands`), que devolve
`GET /v1/assistant/availability` (`docs/specs/llm-providers/contracts/assistant-http.md`, `state: "ready" | "unavailable"`). Com
`unavailable`, a área mostra o aviso e o atalho para as configurações do assistente.

## Decision 13: Dependências novas (FR-039)

**Decision**: nenhuma. Rust: `tauri`, `tauri-plugin-dialog`, `serde`, `serde_json`, `thiserror`, `reqwest`, `libc` já presentes
(`desktop/src-tauri/Cargo.toml`). Interface: `navigator.clipboard.writeText` já usado (`InstallGuide.svelte:80`,
`AssistantSettings.svelte:157`), sem plugin de área de transferência. A imagem `cloudflare/cloudflared` (Apache-2.0) já foi
conferida e fixada por digest na `chat-gateway` (`stack/compose.yaml:173-189`; README); esta feature não muda a imagem.

## Decision 14: Fechamento dos gaps de requisitos dos checklists (FASE 1 de `tasks.md`)

**Origem**: tarefas 1.2 a 1.6; checklists `ux`, `api` e `security`; respostas do dono do produto ao block-002 (dec-032, 2026-12-10).
Todas as decisões abaixo são operacionais (nenhum eixo estrutural); nenhum dado factual de sistema externo foi acrescentado: os
números citados vêm de `desktop/src-tauri/src/limits.rs`, do contrato `gateway-local-http.md` e de `desktop-chat` (Decision 13).

1. **Respostas humanas (1.1)**: contraste pelos tokens do app, sem limiar próprio (FR-036); SC-001 (2 min) e SC-003 (10 s)
   confirmadas; área de transferência, TOCTOU do arquivo do token, token do túnel não invalidado pelo corte e R7 aceitos como riscos
   residuais (spec, "Riscos residuais aceitos"); repetição do aviso a cada ligação validada (spec, Clarifications).
2. **Passo de interação e alcance do corte (CHK014, CHK015; FR-014)**. Opções avaliadas: (A) indicador na barra de status só com o
   túnel ligado (como em FR-007) + ação sempre visível no cabeçalho da área "Compartilhamento" com o túnel desligado; (B) indicador
   também com o túnel desligado e tokens ativos; (C) ação fixa na faixa de ícones. **Escolhida: A**, porque (B) exigiria que a barra de
   status consultasse a lista de tokens da API a cada rodada (consulta nova, não prevista; seria decisão do dono do produto) e (C)
   ocupa a faixa de ícones com uma ação destrutiva sempre exposta. Com o túnel desligado não há caminho externo até o gateway (o
   `gateway` não tem `ports` em `stack/compose.yaml` e roda "sem porta publicada", `CLAUDE.md`, módulo `gateway/`), então a garantia de dois passos de qualquer tela vale com o túnel
   ligado; a opção B continua disponível como mudança de requisito se o dono do produto a quiser.
3. **Formatos de entrada (CHK019; FR-018)**: validade no fuso local do sistema, mostrado, enviada em ISO-8601 com deslocamento; teto
   digitado com vírgula ou ponto, vírgula trocada por ponto como texto, 1 a 6 casas (as 6 casas e o formato enviado são do contrato).
   "Exatamente como recebidos" (FR-023) passa a valer para a exibição dos valores devolvidos pela API.
4. **Paginação única (CHK009, CHK020; FR-044)**: "Carregar mais", páginas de 100, fim por página curta ou vazia, dedup por `id`
   (mesma regra de `desktop-chat`, Decision 13; o contrato não traz total).
5. **Filtro de origem (CHK021; FR-029)**: sobre todas as conversas, com carregamento das páginas restantes ao ativar o filtro.
   Alternativa rejeitada: filtrar só o já carregado (esconderia conversas externas, que é o oposto do objetivo de FR-028/FR-029).
6. **Estados vazios e fechar sem escolher (CHK006, CHK017; FR-041, FR-042)**: textos em `spec.md`; fechar sem escolher equivale a
   "Cancelar" em todo diálogo, exceto a janela do valor do token (FR-020).
7. **Contrato (CHK008, CHK014, CHK025)**: envelopes espelho da API em snake_case, tipos compostos pelo núcleo em camelCase
   (`plan.md`, "Convenções de Borda"); FR-033 com a exceção do corte; motivos de recusa do arquivo do token alinhados entre
   FR-009, US6 e `TunnelConfig.status`.
8. **R7 (CHK012; FR-043)**: requisito condicionado ao resultado da verificação da tarefa 3.5; nada presumido.
