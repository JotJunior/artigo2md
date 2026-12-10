# Implementation Plan: Compartilhamento externo no app desktop

**Feature**: `desktop-sharing` | **Date**: 2026-12-09 | **Spec**: [spec.md](./spec.md)

## Summary

O app ganha a área "Compartilhamento" (entrada própria na faixa de ícones) para controlar o acesso externo da Exceção B: ligar e
desligar o túnel (perfil `tunnel` do Compose, serviço `cloudflared`) depois do aviso obrigatório, emitir, listar e revogar tokens do
gateway (valor visível uma única vez), ver registros de acesso e custo por token, cortar todo acesso externo num gesto, identificar
conversas externas na lista do assistente e decidir o que acontece ao fechar o app com o túnel ligado. Tudo sai do núcleo Rust: o
Compose roda pelo executor já usado pela infraestrutura (`desktop/src-tauri/src/stack/exec.rs`) com os comandos documentados no
`README.md` (`--profile tunnel up --detach cloudflared` / `stop cloudflared`), e a gestão de tokens usa só as rotas de gestão local
do contrato da `chat-gateway` (`/v1/gateway/tokens...`) com o token do app, em `127.0.0.1`. O estado do túnel vem da sondagem
`compose ps` a cada 2 s, sem afirmar conectividade com a Cloudflare. Nenhuma dependência nova; nada muda no gateway, nos contratos
nem no compose. Detalhes e fontes em [research.md](./research.md).

## Technical Context

**Language/Version**: Rust (edition e versão de `desktop/src-tauri/Cargo.toml`); TypeScript + Svelte 5.59.1
(`desktop/package.json`). Sem código Python novo (FR-038).
**Primary Dependencies**: as existentes — `tauri` 2.12.7, `tauri-plugin-dialog` 2.8.4, `serde`, `serde_json`, `thiserror`,
`reqwest` 0.13.5 (`json`), `libc` (`desktop/src-tauri/Cargo.toml`); nenhuma nova (research, Decision 13).
**Storage**: `<repo>/stack/.env` (chave existente `ARTIGO2MD_TUNNEL_TOKEN_FILE`, `stack/.env.example:58-62`); arquivo novo
`sharing-settings.json` em `app_config_dir` (`exitPolicy`, `publicAddress`). Sem banco no app; tokens e registros ficam na API.
**Testing**: `cargo test --locked` em `desktop/src-tauri` (docker falso em script, `test_http.rs`); `npm test` = vitest + jsdom com
IPC simulado; `uv run pytest` inalterado e verde; integração opt-in `ARTIGO2MD_STACK=1` (+ `ARTIGO2MD_DB_TESTS=1`) sem o perfil
`tunnel`.
**Target Platform**: macOS, mesmo alvo do app (fonte: `docs/briefing.md:100`, "App desktop só para macOS por enquanto; runtime
Docker instalado é pré-requisito"; `desktop/src-tauri/tauri.conf.json`); runtime Docker com `docker compose`.
**Project Type**: desktop-app (núcleo Rust + webview).
**Performance Goals**: estado do túnel atualizado a cada rodada do temporizador (2 s, `stack/mod.rs:634`); corte total em até 10 s
com a infraestrutura saudável (SC-003, meta confirmada pelo dono do produto em 2026-12-10, block-002/dec-032; medida no quickstart cenário 5).
**Constraints**: só `127.0.0.1` (FR-031); token do gateway só na resposta de emissão e na janela única (FR-020); arquivo do token do
túnel nunca lido além de `metadata`/abertura (FR-009); uma operação de ciclo de vida por vez (FR-033); textos em pt-BR (FR-035).
Tempos-limite das chamadas de gestão à API: os do `ApiClient::new` já existente (conexão 2 s, `API_CONNECT_TIMEOUT_MS`, `desktop/src-tauri/src/limits.rs:18`; pedido inteiro 60 s, `API_REQUEST_TIMEOUT_MS`, `limits.rs:21`), sem valor novo (detalhe em `contracts/tauri-commands.md`, "Tempos-limite"). Fim da paginação: página curta (FR-044).
**Scale/Scope**: monousuário; tokens e registros paginados de 100 em 100 (padrão do contrato).

## Constitution Check

*GATE: Deve passar antes do Phase 0. Re-checar apos Phase 1.*

| Principio | Status | Notas |
|-----------|--------|-------|
| I. Processamento Local, com Exceções Declaradas | PASS | O app só fala com `127.0.0.1` (API) e com o Docker local; o único tráfego de saída é do contêiner `cloudflared`, ligado pelo usuário após o aviso (Exceção B). Túnel desligado por padrão e nunca ligado sozinho (FR-003); desligar e cortar estão sempre à mão (FR-007, FR-014). Guia sem rede (FR-010). |
| II. Dependências com Licença Permissiva | PASS | Nenhuma dependência nova (research, Decision 13); imagem `cloudflared` Apache-2.0 já conferida e fixada por digest na `chat-gateway`. |
| III. Mensagens em Português | PASS | Todo texto visível em `desktop/src/lib/messages.ts` (e `sharing-guide.ts`); códigos técnicos nunca como mensagem principal. |
| IV. Testes Antes do Commit | PASS | Cobertura automatizada sem Docker/rede/conta (quickstart [auto]); integração opt-in isolada; perfil `tunnel` real só manual. |
| V. Veracidade de Dados | PASS | Rotas e campos só do contrato publicado; comandos do README; guia com URLs e datas oficiais; pontos não observados marcados "a validar" com dono (seção Riscos). |

## Project Structure

### Documentation (this feature)

```
docs/specs/desktop-sharing/
├── spec.md
├── plan.md              # este arquivo
├── research.md          # Phase 0
├── data-model.md        # Phase 1
├── quickstart.md        # Phase 1
└── contracts/
    ├── tauri-commands.md
    └── external-processes.md
```

### Source Code (repository root)

```
desktop/src-tauri/src/
├── sharing/                     # NOVO
│   ├── mod.rs                   # TunnelStatus, sondagem (ps --format json) e regra de estados (research D2)
│   ├── tunnel.rs                # ligar/desligar, idempotência, comando manual (D4, D5)
│   ├── token_file.rs            # validação do arquivo do token do túnel, sem ler conteúdo (D6)
│   ├── settings.rs              # sharing-settings.json (D7)
│   ├── cut.rs                   # corte: partes independentes (D8)
│   ├── exit.rs                  # política de saída, canal ExitPrompt (D9)
│   ├── commands.rs              # comandos Tauri (contracts/tauri-commands.md)
│   └── fixtures/compose-ps.jsonl
├── api_client/gateway.rs        # NOVO: rotas /v1/gateway/tokens... (contrato gateway-local-http.md)
├── api_client.rs                # + mod gateway
├── stack/instance_lock.rs       # + OperationKind StartTunnel, StopTunnel, CutAccess
├── stack/env_file.rs            # + EnvEdits.tunnel_token_file, chave ARTIGO2MD_TUNNEL_TOKEN_FILE
├── stack/lifecycle.rs           # stop_stack desliga o túnel antes do down.sh (D10)
├── stack/mod.rs                 # InfraSnapshot.tunnel; sondagem do túnel no tick
├── chat/types.rs                # Conversation.gateway_token_id
├── error.rs                     # novos ErrorCode
└── lib.rs                       # registro dos comandos; intercept_close com a etapa do túnel (D9)

desktop/src/
├── components/
│   ├── SharingView.svelte       # NOVO: área com abas Túnel / Tokens / Registros (padrão JetBrains: painel + abas)
│   ├── TunnelPanel.svelte       # NOVO: estado, ligar/desligar, lembrete, endereço informado, guia
│   ├── PrivacyNoticeDialog.svelte  # NOVO: aviso de FR-002 (sem "não mostrar de novo")
│   ├── TokenList.svelte         # NOVO: lista paginada, custo, bloqueio, revogar
│   ├── TokenIssueForm.svelte    # NOVO
│   ├── TokenRevealDialog.svelte # NOVO: valor uma única vez, copiar, aviso ao fechar sem copiar
│   ├── AccessRecords.svelte     # NOVO: registros paginados, aviso do IP, apagar
│   ├── CutAccessDialog.svelte   # NOVO: confirmação curta e resultado por parte
│   ├── ExitTunnelDialog.svelte  # NOVO: Desligar e sair / Sair sem desligar / Cancelar; falha com comando manual
│   ├── Sidebar.svelte           # + entrada "Compartilhamento"
│   ├── StatusBar.svelte         # + indicador textual "Acesso externo ligado" → corte
│   ├── ConversationList.svelte  # + marca "externa", rótulo, filtro de origem
│   ├── AssistantView.svelte     # + aviso de devolução de orçamento ao apagar conversa externa
│   └── SettingsView.svelte      # + preferência de saída
├── lib/
│   ├── sharing.ts               # NOVO: call<T> dos comandos
│   ├── sharing.svelte.ts        # NOVO: store da área (tokens, páginas, cache de rótulos)
│   ├── sharing-guide.ts         # NOVO: guia estático com fontes (D3)
│   ├── types.ts                 # + View "sharing", TunnelStatus, ERROR_CODES
│   ├── chat.ts                  # + Conversation.gateway_token_id
│   ├── messages.ts              # + textos pt-BR, tradução dos 22 outcome
│   └── icons.ts                 # + ícone da área
└── App.svelte                   # + bloco da view; ExitTunnelDialog montado sempre; sharing_exit_watch

desktop/tests/                   # NOVOS: sharing-*.test.ts (store, componentes, a11y, contrato, display-security)
desktop/src-tauri/tests/sharing_roundtrip.rs   # NOVO, opt-in ARTIGO2MD_STACK=1
```

**Structure Decision**: módulo `sharing/` no núcleo, paralelo a `stack/` e `chat/`, reutilizando `stack::exec`, `stack::runtime`,
`stack::env_file`, `stack::instance_lock` e `api_client` em vez de duplicá-los. Na interface, uma view nova com abas segue a
disposição do app (faixa de ícones, abas, painéis, barra de status).

## Convenções de Borda

| Camada | Case style | Validação | Fonte da verdade |
|--------|------------|-----------|------------------|
| Nomes de comando Tauri | snake_case | `generate_handler!` + lista fechada testada | `contracts/tauri-commands.md`; `desktop/src-tauri/src/lib.rs` |
| Argumentos de comando (TS → Rust) | camelCase | conversão padrão do Tauri; `deny_unknown_fields` na entrada | `contracts/tauri-commands.md` |
| Tipos próprios do app no IPC (`TunnelStatus`, `SharingSettings`, `CutResult`, `ExitPrompt`) | camelCase | serde `rename_all = "camelCase"` | `data-model.md`; `desktop/src/lib/types.ts` |
| Tipos espelho da API no IPC (`GatewayToken`, `AccessRecord`, `Conversation.gateway_token_id`) | snake_case (o do contrato) | serde sem `deny_unknown_fields` (aditivo ignorado) | `docs/specs/chat-gateway/contracts/gateway-local-http.md`; `docs/specs/chat-engine/contracts/chat-http.md` |
| Corpo JSON enviado à API | snake_case | o núcleo monta o corpo do contrato; `extra="forbid"` na API | `gateway-local-http.md`, `POST /v1/gateway/tokens` |
| Envelopes de resposta da API repassados sem transformação (`{tokens}`, `{token, cancelled_generations}` de `gateway_token_revoke`, `{revoked_tokens, cancelled_generations}`, `AccessRecordPage`) | snake_case (o do contrato; são espelho da API) | serde sem `deny_unknown_fields` | `gateway-local-http.md` |
| Tipos que o **núcleo compõe** a partir de mais de uma fonte (`CutResult`, `TunnelStatus`, `ExitPrompt`) | camelCase (ex.: `CutResult.cancelledGenerations`, que copia `cancelled_generations` da API) | serde `rename_all = "camelCase"` | `data-model.md` |
| Decimais (`cost_cap_usd`, `computed_usd`) | string | nunca convertidos a número no app; a vírgula digitada no teto é trocada por ponto só como texto (FR-018) | `gateway-local-http.md` |
| `<repo>/stack/.env` | UPPER_SNAKE (existente) | `env_file::edit` | `stack/.env.example` |
| `sharing-settings.json` | camelCase | serde + validação | `data-model.md` |
| JSON Lines do `compose ps` | chaves do Compose (`Service`, `State`, `Health`) | parse tolerante | `contracts/external-processes.md` |
| Textos ao usuário | pt-BR | testes de mensagens | `desktop/src/lib/messages.ts` |

**Mapper layer**: serde no Rust; sem ORM. Sem Zod: a interface confia no tipo do comando (padrão `call<T>` de `desktop/src/lib/api.ts`).

## Segurança (entrada para o gate owasp-security)

- **Token do gateway**: existe só em `IssuedToken.token`; `Debug` mascarado, registrado no `Masker` antes de qualquer log; na
  interface, só no estado local do diálogo de exibição única; nunca em store, `localStorage`, configuração, relatório ou fixture
  (os testes usam um valor gerado pelo servidor falso e procuram por ele nos artefatos, SC-004). Risco residual declarado: o valor
  copiado fica na área de transferência do sistema até o usuário copiar outra coisa (o app não limpa a área de transferência; a
  janela avisa disso). **Aceito pelo dono do produto** em 2026-12-10 (block-002, item 3, dec-032); não é requisito novo.
- **Token do app**: só no núcleo (`api_port_and_token`); nunca em resposta de comando, canal ou log.
- **Arquivo do token do túnel**: só caminho; validação por `symlink_metadata` (sem seguir link), tamanho e abertura sem leitura;
  fora do repositório; revalidado antes de cada ligar (reduz TOCTOU; o bind do Docker resolve o caminho de novo, risco residual
  aceito por ser arquivo do próprio usuário e confirmado pelo dono do produto, block-002, item 5, dec-032). Trocar o arquivo com o
  túnel ligado é recusado (`tunnelRunning`, FR-009). Caracteres que quebram o `.env` (controle, `$`, aspas, `#`) recusados (injeção de
  linha no `.env`).
- **Texto vindo do servidor/usuário** (`label`, `route`, `origin`, `publicAddress`, `outcome` desconhecido): interpolação de texto
  do Svelte, nunca `{@html}` (FR-024); teste de exibição com marcação (padrão `chat-display-security.test.ts`).
- **Comando manual**: só exibido, nunca executado; caminhos com aspas simples POSIX.
- **Concorrência**: gate único + `flock` entre instâncias (FR-033).
- **Aviso obrigatório**: o núcleo recusa `tunnel_start` sem `privacyNoticeConfirmed: true` (SC-002 também no núcleo).
- **Token do túnel vazado** (fora do app): quem tem o token pode rodar o túnel ("Anyone with access to the token will be able to
  run the tunnel", doc da Cloudflare, research D3); o corte do app não invalida esse token. O guia inclui, com a mesma fonte, o
  passo "Rotate token" (e desconectar réplicas) para suspeita de vazamento; os tokens do gateway continuam revogados pelo corte. Risco residual **aceito pelo dono do produto**
  (block-002, item 5, dec-032); registrado na spec (FR-010, FR-014, "Riscos residuais aceitos").
- **Gate owasp-security (2026-12-09)**: 0 achados `confirmed` critical/high; F1 `needs_validation` (risco R7); notas de
  endurecimento incorporadas acima. O dono do produto aceitou o tratamento de R7 pela recusa de iniciar a infraestrutura e de ligar o
  túnel (block-002, item 5, dec-032), agora requisito condicionado em FR-043 (verificação na tarefa 3.5).
- **Aviso a cada ligação**: a repetição do aviso de FR-002 foi validada pelo dono do produto (block-002, item 4, dec-032); deixou
  de ser premissa do agente.

## Rastreabilidade FR → design

| FR | Onde |
|----|------|
| FR-001, FR-003, SC-006 | research D2; `sharing/mod.rs`; `InfraSnapshot.tunnel` |
| FR-002, FR-011, SC-002 | `PrivacyNoticeDialog.svelte`; `tunnel_start.privacyNoticeConfirmed`; lembrete em `TunnelPanel.svelte` |
| FR-004, FR-005 | contracts `tunnel_start`/`tunnel_stop`; research D4 |
| FR-006, SC-005 | research D10; `lifecycle::stop_stack` |
| FR-007, FR-036 | `StatusBar.svelte`; `Sidebar.svelte`; a11y (texto + `role=status`, nunca só cor); contraste pelos tokens do app, sem limiar próprio |
| FR-008 | `SharingSettings.publicAddress` |
| FR-009, FR-010, US6 | research D3, D6; `token_file.rs`; `sharing-guide.ts` |
| FR-012 | research D12 |
| FR-013 | research D5, D9; `exit.rs`; `ExitTunnelDialog.svelte`; `SettingsView.svelte` |
| FR-014 a FR-017, SC-003 | `sharing_cut_all`; `CutResult`; research D8; ação do corte também no cabeçalho de `SharingView.svelte` (túnel desligado) e indicador da `StatusBar.svelte` (túnel ligado) |
| FR-018 a FR-024, SC-004 | `gateway_token_*`; `TokenIssueForm`/`TokenRevealDialog`/`TokenList` |
| FR-025 a FR-027, SC-009 | `gateway_access_records_*`; `AccessRecords.svelte` |
| FR-028 a FR-030 | research D11 |
| FR-031, FR-032 | research D1; `api_client/gateway.rs` |
| FR-033, FR-034 | research D8; operações em segundo plano com etapa no `InfraSnapshot.operations` |
| FR-035, SC-007 | `messages.ts`; testes de mensagens e de teclado |
| FR-037 | área abre sem infraestrutura e mostra o motivo |
| FR-038, FR-039 | nada muda fora de `desktop/`; nenhuma dependência nova |
| FR-040, SC-008 | quickstart [auto]/[stack]/[manual] |
| FR-041, FR-042 | textos em `messages.ts`; estados vazios em `TokenList`, `AccessRecords`, `ConversationList` e `TokenIssueForm`; fechar sem escolher = cancelar em todos os diálogos da feature (teste de componente) |
| FR-043 | tarefa 3.5; recusa em `stack/lifecycle.rs` (iniciar) e `sharing/tunnel.rs` (ligar), conforme a verificação (R7) |
| FR-044 | `sharing.svelte.ts` ("Carregar mais", dedup por `id`, fim por página curta ou vazia) |

## Riscos e pontos a validar na implementação

| # | Ponto | Dono / como se valida |
|---|-------|------------------------|
| R1 | Forma real das linhas de `compose ps --all --format json` e se o `cloudflared` aparece com/sem `--profile tunnel` | tarefa de implementação da sondagem: captura em projeto isolado, fixture com versão e data (research D2) |
| R2 | Caminho com espaço em `ARTIGO2MD_TUNNEL_TOKEN_FILE` | teste opt-in `--profile tunnel config` (quickstart cenário 10) |
| R3 | `down.sh` com `cloudflared` parado anexado à rede `edge` | operador, quickstart cenário 8 passo 7 (manual; nenhum teste automatizado cria o contêiner do perfil `tunnel`, FR-040) |
| R4 | Ordem dos passos do painel da Cloudflare e leitura do arquivo `0600` pelo contêiner | operador, quickstart cenário 9 (manual) |
| R5 | Esperas de 15 s (ligar), 120 s/30 s (tempos-limite do Compose) e 10 s do corte (meta confirmada, SC-003); chamadas de gestão herdam 2 s/60 s do `ApiClient` | medição no quickstart (cenários 3 e 5); ajuste registrado em Decisão |
| R7 | (aceito pelo dono do produto, block-002; requisito FR-043) Gate owasp-security F1 (needs_validation): se o Compose aplica `COMPOSE_PROFILES` lido do arquivo passado por `--env-file`, uma linha `COMPOSE_PROFILES=tunnel` no `stack/.env` faria "Iniciar infraestrutura" (`up.sh`) subir o `cloudflared` sem o aviso (FR-002/FR-003) | implementação: conferir no teste opt-in com `… config --services` (sem subir nada) se o serviço `cloudflared` entra com essa linha; se entrar, o núcleo recusa iniciar a infraestrutura e ligar o túnel enquanto o `.env` tiver `COMPOSE_PROFILES` e explica como remover a linha |
| R6 | `up` do `cloudflared` sem `--no-deps` com o `gateway` já saudável | o pré-requisito de FR-004 garante as dependências no ar; teste [auto] confere que o app não chama `up` sem gateway saudável |

## Complexity Tracking

Sem violações da constitution.

## Re-check pós-design

| Principio | Status | Notas |
|-----------|--------|-------|
| I | PASS | Design não abre porta, não contata serviço externo e mantém o túnel sob ação explícita do usuário; o estado nunca afirma acesso pela internet. |
| II | PASS | Zero dependências novas. |
| III | PASS | Catálogo pt-BR; tradução dos 22 `outcome`; valor desconhecido mostrado como veio. |
| IV | PASS | Sem Docker/rede nos testes padrão; opt-in isolado; perfil `tunnel` nunca sobe em teste. |
| V | PASS | Fontes citadas em research; pontos não observados listados em Riscos com dono. |
