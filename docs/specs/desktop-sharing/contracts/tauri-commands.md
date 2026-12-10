# Contracts: comandos Tauri de desktop-sharing

Os 15 comandos abaixo são novos e foram implementados e registrados em `generate_handler!` com estes nomes [reconciled:updated 2026-12-10 evidence=desktop/src-tauri/src/lib.rs:366]. Convenções herdadas, sem mudança:
nome em snake_case; `async` com trabalho bloqueante em `run_blocking` (`desktop/src-tauri/src/commands.rs:96`); resultado
passado por `state.logged(...)` (registro mascarado); erro serializado como `{code, detail: null}` (`desktop/src-tauri/src/error.rs`,
`impl Serialize for AppError`); todo `ErrorCode` novo entra em `ErrorCode::ALL` e em `ERROR_CODES` de `desktop/src/lib/types.ts`
(teste `desktop/tests/contract.test.ts`). A interface chama tudo por `desktop/src/lib/sharing.ts` (`call<T>`, como
`desktop/src/lib/chat.ts`). Nenhum nome contém as palavras barradas pela guarda (`delete`, `remove`, `cancel`, `retry`,
`reprocess`, `engine`, `history`, `events`, `stream`; `desktop/src-tauri/src/project_commands.rs:598`). Registro com o prefixo
`sharing::commands::` em `generate_handler!` (`desktop/src-tauri/src/lib.rs`), com lista fechada testada (padrão de
`CHAT_COMMANDS`, `desktop/src-tauri/src/chat/commands.rs:30`).

Nenhum comando recebe nem devolve o token do app, o conteúdo do arquivo do token do túnel ou a credencial interna do gateway.
Nenhum comando abre conexão fora de `127.0.0.1` (FR-031). Tipos em [../data-model.md](../data-model.md).

## Túnel

### tunnel_start

**Request**: `{ "privacyNoticeConfirmed": true }`. Qualquer outro valor ⇒ `confirmationRequired` (código existente, `desktop/src-tauri/src/error.rs`), nada executado (defesa em
profundidade de FR-002/SC-002; o aviso é da interface).
**Response (ok)**: `{ "alreadyInState": boolean }`.
**Pré-condições** (nesta ordem, nada executado se falhar): gate livre (`OperationInProgress` / `AnotherInstance`); runtime `ready`
(`dockerNotReady`, código existente, com o diagnóstico de `desktop-stack-control`, inclusive `dockerUntrusted`); repositório ok; `TunnelConfig.status == "ok"`
revalidado agora (`tunnelNotConfigured` / `tunnelTokenFileInvalid`); `gateway` `running`+`healthy` (`gatewayUnhealthy`).
**Efeito**: `… --profile tunnel up --detach cloudflared` (contracts/external-processes.md) e espera de até 15 s por `running`.
**Erros novos**: `tunnelNotConfigured`, `tunnelTokenFileInvalid`, `gatewayUnhealthy`,
`tunnelStartFailed`.

### tunnel_stop

**Request**: sem argumentos. **Response (ok)**: `{ "alreadyInState": boolean }`.
Exige gate livre e runtime `ready`; **não** exige a API (FR-004). Falha ⇒ `tunnelStopFailed` (o `detail` do `AppError` continua `null`); a interface obtém o comando manual por
`tunnel_manual_stop_command`, abaixo.

### tunnel_manual_stop_command

**Request**: sem argumentos. **Response**: `{ "command": string }` — texto da research, Decision 5. Não executa nada. Sem pasta do repositório conhecida não há texto a mostrar: `repoInvalid`.

### tunnel_token_file_pick

**Request**: sem argumentos. Abre o seletor de arquivo nativo (`tauri-plugin-dialog`, já usado em `pick_repo_folder`).
**Response**: `{ "path": string | null, "check": TunnelConfig }` — `path` `null` se o usuário fechou o seletor. **Não grava nada**.

### tunnel_token_file_save

**Request**: `{ "path": string }`. Revalida (research, Decision 6) e grava em `<repo>/stack/.env` (`env_file::edit`).
**Response**: `TunnelConfig`. Exige gate livre (`InstanceGate::ensure_idle`, `instance_lock.rs:199`) e túnel não `on`/`starting`
(trocar o arquivo com o túnel ligado não tem efeito até religar; recusa `tunnelRunning`; requisito em FR-009 e US6 cenário 5). Erros: `tunnelTokenFileInvalid`
(o motivo vem no `status` de `tunnel_token_file_pick`, chamado antes), `repoInvalid` (existente).

## Configurações

### sharing_settings_get / sharing_settings_save

**Request (save)**: `{ "exitPolicy": ..., "publicAddress": string | null }`. **Response**: `SharingSettings`.
`publicAddress` é guardado como texto; nenhuma verificação de rede (FR-008).

## Tokens e registros (API, rotas de `gateway-local-http.md`)

Todos leem porta e token do app por `stack::config::api_port_and_token` (`desktop/src-tauri/src/stack/config.rs:138`); sem token ⇒
`assistant_not_configured_error()` local, sem rede (`desktop/src-tauri/src/api_client/assistant.rs`). Erros da API mapeados como no
chat: `app_token_invalid`, `assistant_not_configured`, `origin_not_allowed`, `not_found`, `validation_failed`, `invalid_request`,
`database_unavailable`, `internal_error` ⇒ mensagem do catálogo ou a `message` pt-BR da API (FR-032). Falha de transporte ⇒
`apiUnavailable` (código existente).

| Comando | Request | Rota (contrato) | Response |
|---------|---------|-----------------|----------|
| `gateway_token_issue` | `IssueTokenInput` | `POST /v1/gateway/tokens` | `IssuedToken` |
| `gateway_token_list` | `{ "limit": number, "offset": number }` | `GET /v1/gateway/tokens` | `{ "tokens": GatewayToken[] }` |
| `gateway_token_revoke` | `{ "tokenId": number }` | `POST /v1/gateway/tokens/{token_id}/revoke` | `{ "token": GatewayToken, "cancelled_generations": number }` |
| `gateway_access_records_list` | `{ "tokenId", "limit", "offset" }` | `GET /v1/gateway/tokens/{token_id}/access-records` | `AccessRecordPage` |
| `gateway_access_records_clear` | `{ "tokenId": number }` | `DELETE /v1/gateway/tokens/{token_id}/access-records` | `null` (204) |

`gateway_token_issue` recebe os quatro campos de `IssueTokenInput` como argumentos planos (`label`, `projectIds`, `expiresAt`, `costCapUsd`), como `gateway_token_revoke` recebe `tokenId`; o núcleo confere antes de enviar (rótulo aparado de 1 a 200 caracteres sem controle, projetos ≥ 1 sem repetição, validade preenchida, teto no formato do contrato) e recusa com `invalidParams` sem tocar a rede.

`limit`/`offset`: a interface usa páginas de 100 (padrão do contrato, faixa 1 a 500). `gateway_token_issue` não é repetido
automaticamente em falha de transporte (emitir não é idempotente, contrato); após falha de transporte na emissão o resultado é
desconhecido, e a interface manda conferir a lista antes de emitir de novo (spec, Edge Cases).

**Fim da paginação (FR-044)**: `{"tokens": [...]}` e `AccessRecordPage` trazem só os itens (sem total, sem cursor; fonte:
`gateway-local-http.md`, `GET /v1/gateway/tokens` e `.../access-records`). Regra única da interface para os dois: pedir
`limit = 100` com `offset` crescendo de 100 em 100 a partir de 0; uma página com menos de 100 itens é a última; uma página cheia
mantém "Carregar mais" oferecida, e uma página seguinte vazia declara o fim sem erro. Itens repetidos entre páginas (novos itens deslocam
o `offset`) são deduplicados por `id`. A mesma regra serve ao carregamento completo da listagem de tokens para os rótulos de
conversas externas (research, Decision 11) e ao filtro da lista do assistente (FR-029).

**Tempos-limite (CHK010)**: as cinco chamadas acima usam o `ApiClient::new` existente, sem valor novo: conexão 2 s
(`API_CONNECT_TIMEOUT_MS`, `desktop/src-tauri/src/limits.rs:18`) e pedido inteiro 60 s (`API_REQUEST_TIMEOUT_MS`, `limits.rs:21`); estouro
vira falha de transporte, `apiUnavailable` (`desktop/src-tauri/src/api_client.rs:371-374`, tipo `timeout`). A ausência de valor
específico para cada rota é deliberada (não há fonte que sustente um tempo menor) e a medição fica no quickstart (cenários 3 e 5, R5);
ajuste só por Decisão registrada. No corte, `revoke-all` usa o mesmo tempo; a meta de 10 s (SC-003, confirmada) vale com a infraestrutura
saudável, não com a API travada, caso em que a interface mostra a etapa atual de cada parte (FR-034).

## Corte

### sharing_cut_all

**Request**: `{ "confirmed": true }`. **Response**: `CutResult` (sempre `ok` quando o pedido é aceito; falhas ficam dentro do
resultado, FR-015).
**Efeito**: em paralelo lógico, sem uma parte depender da outra: (a) túnel — tenta o gate `CutAccess`; ocupado ⇒ `tunnel: "busy"`;
runtime indisponível ⇒ `"failed"` com comando manual; senão o mesmo efeito de `tunnel_stop`; (b) tokens —
`POST /v1/gateway/tokens/revoke-all`. `revokedTokens`/`cancelledGenerations` só vêm da resposta da API (nunca estimados).

## Saída do app

### sharing_exit_watch

**Request**: `{ "onPrompt": Channel<ExitPrompt> }`. Registrado uma vez pelo `App.svelte` ao montar; substitui o canal anterior.
**Response**: `null`.

### sharing_exit_decide

**Request**: `{ "choice": ExitChoice }`. **Response**: `null`. A escolha chega como texto e é conferida à mão: valor desconhecido é `invalidParams` (nada é executado); uma escolha que não responde à pergunta aberta (ou sem pergunta aberta) é ignorada. `stopAndExit`/`retry` desligam o túnel (operação `StopTunnel`) e, se
der certo, retomam o fechamento existente; falha ⇒ novo `ExitPrompt { kind: "stopFailed" }`. `exitWithoutStopping`/`exitAnyway`
retomam o fechamento sem desligar. `cancel` libera o fechamento suspenso sem encerrar; é também o que a interface envia quando o diálogo é fechado sem escolha (Esc, clique fora, botão de fechar), nos três tipos de `ExitPrompt` (FR-042). `ExitPrompt.kind = "askUnconfirmed"` (sondagem na saída falha ou ilegível, FR-013d) responde às mesmas escolhas de `"ask"`.

## Alterações em comandos existentes

- `get_infra_snapshot` / `refresh_infra`: `InfraSnapshot` ganha `tunnel: TunnelStatus` (aditivo).
- `stop_stack`: desliga o túnel antes do `down.sh` (research, Decision 10); erro novo possível `tunnelStopFailed`.
- `conversation_list` / `conversation_get`: `Conversation` ganha `gateway_token_id` (aditivo, passado adiante).

## Error Responses (novos `ErrorCode`)

| code | Quando | Mensagem (pt-BR, catálogo `messages.ts`) |
|------|--------|------------------------------------------|
| `tunnelNotConfigured` | sem `ARTIGO2MD_TUNNEL_TOKEN_FILE` | "Configure o arquivo do token do túnel antes de ligar." |
| `tunnelTokenFileInvalid` | validação falhou | "O arquivo do token do túnel não pode ser usado. Escolha outro arquivo nas configurações do compartilhamento." (o motivo específico aparece pelo `status` de `TunnelConfig`, com mensagem própria por valor) [reconciled:updated 2026-12-10 evidence=desktop/src/lib/messages.ts:243] |
| `gatewayUnhealthy` | gateway fora de `running`+`healthy` | "O túnel depende do gateway no ar. Inicie a infraestrutura." |
| `tunnelStartFailed` | `up` falhou ou contêiner não ficou em execução | "Não foi possível ligar o túnel. Veja os registros com: docker compose -p artigo2md logs cloudflared" |
| `tunnelStopFailed` | `stop` falhou | "Não foi possível desligar o túnel." + comando manual |
| `tunnelRunning` | trocar arquivo com túnel ligado | "Desligue o túnel antes de trocar o arquivo do token." |
| `composeProfilesSet` | `stack/.env` tem uma linha `COMPOSE_PROFILES` (FR-043, R7) ao iniciar a infraestrutura ou ligar o túnel; nada é executado | "O arquivo stack/.env do repositório tem uma linha COMPOSE_PROFILES ... apague essa linha e tente de novo." |

Os textos acima são rascunho de interface (não dado de sistema); a revisão final é da implementação.
