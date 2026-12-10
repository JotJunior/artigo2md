# Data Model: desktop-sharing

**Feature**: `desktop-sharing` | **Date**: 2026-12-09 | **Spec**: [spec.md](./spec.md)

Tipos do núcleo Rust e da interface. Todo tipo e nome novo deste arquivo foi implementado com estes nomes e formas e conferido pelo teste de contrato da interface [reconciled:updated 2026-12-10 evidence=desktop/src/lib/types.ts:757]. Os
tipos que espelham a API (`GatewayToken`, `AccessRecord`, `RevokeAllResult`, `Conversation.gateway_token_id`) usam os nomes de
campo do contrato publicado, sem renomear (`docs/specs/chat-gateway/contracts/gateway-local-http.md`;
`docs/specs/chat-engine/contracts/chat-http.md:54,73`). Os tipos próprios do app usam camelCase no IPC (convenção de
`desktop-stack-control`, `docs/specs/desktop-stack-control/plan.md`, "Convenções de Borda").

Nenhum tipo guarda o valor de token do gateway, o token do app nem o conteúdo do arquivo do token do túnel; a única exceção é
`IssuedToken.token`, que existe só na resposta de emissão (FR-020).

## Entity: TunnelStatus (campo `tunnel` novo de `InfraSnapshot`)

| Field | Type | Description |
|-------|------|-------------|
| state | `"off"` \| `"starting"` \| `"on"` \| `"problem"` | textos "desligado", "ligando", "ligado", "com problema" (FR-001); regra em research, Decision 2 |
| reason | `null` \| `"probeFailed"` \| `"gatewayUnhealthy"` \| `"containerState"` \| `"runtimeUnavailable"` | por que `problem` (ou `off` por runtime indisponível); texto em `messages.ts` |
| containerState | string \| null | `State` do `cloudflared` como o Compose devolveu (mostrado pelo valor original se desconhecido) |
| gatewayHealthy | boolean \| null | `gateway` `running` + `healthy`; `null` sem sondagem |
| checkedAt | string (ISO 8601) \| null | horário da última sondagem (FR-001) |
| config | `TunnelConfig` | configuração lida no mesmo ciclo |

`InfraSnapshot` (`desktop/src-tauri/src/stack/mod.rs:155`) ganha `tunnel: TunnelStatus`; o tipo TS espelho em
`desktop/src/lib/types.ts`.

### State transitions

```
off --(Ligar, aviso confirmado, condições ok)--> starting --(sondagem: running + gateway healthy)--> on
starting --(up falhou | contêiner saiu | 15 s sem running)--> off (operação falhou, mensagem)
on --(Desligar | Cortar | Parar infraestrutura | saída "Desligar e sair")--> off
on --(gateway deixa de estar healthy | cloudflared restarting/paused/dead)--> problem
problem --(condição volta)--> on ;  problem --(Desligar)--> off
qualquer --(runtime deixa de estar ready)--> off (reason=runtimeUnavailable)
```

Nenhuma transição para `starting`/`on` parte de abrir o app, iniciar a infraestrutura ou reabrir (FR-003).

## Entity: TunnelConfig

| Field | Type | Description |
|-------|------|-------------|
| tokenFile | string \| null | caminho registrado em `ARTIGO2MD_TUNNEL_TOKEN_FILE` de `<repo>/stack/.env` (nunca o conteúdo) |
| status | `"notConfigured"` \| `"ok"` \| `"notAbsolute"` \| `"missing"` \| `"notRegularFile"` \| `"empty"` \| `"unreadable"` \| `"insideRepo"` \| `"unsupportedChars"` | resultado da validação (research, Decision 6) |
| wideMode | boolean | arquivo legível por grupo/outros (aviso, não recusa); implementado como a presença de qualquer bit de leitura de grupo ou outros no modo do arquivo aberto [reconciled:updated 2026-12-10 evidence=desktop/src-tauri/src/sharing/token_file.rs:108] |

Motivos de `status` ⇄ recusas de FR-009 e US6 cenário 2: `notConfigured` (sem caminho registrado), `notAbsolute`, `missing`, `notRegularFile` (inclui link simbólico), `empty`, `unreadable`, `insideRepo` e `unsupportedChars` (caractere de controle, `$`, aspas, `#` ou espaço nas pontas); cada um tem mensagem própria em português.

## Entity: SharingSettings (arquivo `sharing-settings.json`, `app_config_dir`)

| Field | Type | Description |
|-------|------|-------------|
| schemaVersion | number | `1` |
| exitPolicy | `"ask"` \| `"stopAndExit"` \| `"exitWithoutStopping"` | FR-013(b); padrão `"ask"` |
| publicAddress | string \| null | endereço informado pelo usuário (FR-008), 1 a 2048 caracteres sem caractere de controle (limite implementado como `PUBLIC_ADDRESS_MAX_CHARS`) [reconciled:updated 2026-12-10 evidence=desktop/src-tauri/src/sharing/settings.rs:27]; nunca verificado nem aberto |

Modo `0600`, gravação atômica, `deny_unknown_fields` com `#[serde(default)]` nos campos (mesmo padrão de
`desktop/src-tauri/src/stack/stack_settings.rs:24,71-73`). Arquivo ilegível ⇒ padrões, com aviso no registro do app.

## Entity: GatewayToken (espelho de `GatewayToken` do contrato)

| Field | Type (JSON) | Description |
|-------|-------------|-------------|
| id | integer | identificador |
| label | string | rótulo (texto puro, FR-024) |
| project_ids | integer[] | projetos liberados |
| expires_at | string ISO-8601 | validade |
| cost_cap_usd | string decimal | teto, mostrado exatamente como recebido (FR-023) |
| state | `"active"` \| `"expired"` \| `"revoked"` | "ativo", "expirado", "revogado"; valor desconhecido mostrado pelo original |
| computed_usd | string decimal | custo calculado (não soma respostas sem custo) |
| unpriced_responses | integer | respostas sem custo calculado |
| unpriced_limit | integer | limite em vigor (vem da API; nunca fixado no app, FR-019) |
| local_zero_responses | integer | respostas de custo zero em modelo local |
| blocked_reason | `"cost_cap_reached"` \| `"unpriced_limit_reached"` \| null | motivo de bloqueio de token `active` |
| created_at | string ISO-8601 | criação |
| revoked_at | string ISO-8601 \| null | revogação |
| last_used_at | string ISO-8601 \| null | último uso |

No Rust, `serde` sem `deny_unknown_fields` (campos aditivos do contrato são ignorados) e os decimais ficam `String` (nunca `f64`).
`state` e `blocked_reason` são `String` no IPC para que valor novo não quebre a leitura (FR-025, SC-009).

## Entity: IssueTokenInput (entrada de `gateway_token_issue`)

| Field | Type | Regra no app (antes de enviar) |
|-------|------|--------------------------------|
| label | string | 1 a 200 caracteres após remover espaços das pontas, sem caractere de controle (limites do contrato, `gateway-local-http.md`, "Códigos de erro") |
| projectIds | integer[] | ≥ 1, sem repetição, só projetos ativos da listagem de projetos |
| expiresAt | string | ISO-8601 com fuso, no futuro (montado pela interface a partir de data e hora **no fuso local do sistema, mostrado no formulário**, com o deslocamento desse fuso; FR-018) |
| costCapUsd | string | formato **enviado** ao contrato: dígitos, ponto opcional e 1 a 6 casas, > 0, sem sinal/expoente/vírgula (`gateway-local-http.md`, "Formato de `cost_cap_usd` na entrada"). O usuário pode **digitar** vírgula ou ponto (pt-BR); a interface troca a vírgula por ponto como texto, sem converter a número, e recusa separador de milhar antes de enviar (FR-018) |

Limites superiores (validade e teto) **não** existem no app (FR-019): a recusa `422 validation_failed` da API é traduzida citando o
campo. O núcleo envia o corpo do contrato (`label`, `project_ids`, `expires_at`, `cost_cap_usd`).

## Entity: RevokeTokenResult e RevokeAllResult (espelhos das respostas de revogação)

Envelopes que repassam a resposta da API sem transformação, por isso em snake_case (`plan.md`, "Convenções de Borda"; fonte:
`docs/specs/chat-gateway/contracts/gateway-local-http.md`, `POST /v1/gateway/tokens/{token_id}/revoke` e `.../revoke-all`):

| Tipo | Campos (JSON) |
|------|---------------|
| `RevokeTokenResult` (resposta de `gateway_token_revoke`) | `token`: `GatewayToken`; `cancelled_generations`: integer |
| `RevokeAllResult` (resposta da API em `revoke-all`, consumida por `sharing_cut_all`) | `revoked_tokens`: integer; `cancelled_generations`: integer |

O tipo composto pelo núcleo, `CutResult` (abaixo), é próprio do app e usa camelCase (`revokedTokens`, `cancelledGenerations`), copiando os
valores de `RevokeAllResult` sem estimar nem converter. Serde sem `deny_unknown_fields` nos dois espelhos.

## Entity: IssuedToken (resposta de `gateway_token_issue`)

| Field | Type | Description |
|-------|------|-------------|
| gatewayToken | `GatewayToken` | o token criado, sem valor |
| token | string | o valor (`a2m_gw_...` segundo o contrato), presente SÓ nesta resposta |

Regras: o `Debug` do tipo no Rust mascara `token`; o valor é registrado no `Masker` do registro do app antes de qualquer log
(`stack/secret.rs`); a interface o guarda só no estado local do componente da janela de exibição única e o descarta ao fechá-la
(FR-020). Nenhum store, `localStorage` nem arquivo o recebe.

## Entity: AccessRecord (espelho do contrato)

| Field | Type | Description |
|-------|------|-------------|
| id | integer | ordem |
| occurred_at | string ISO-8601 | data e hora |
| method | string | conjunto fixo do contrato (`data-model.md` da chat-gateway, AccessRecord); desconhecido mostrado como veio |
| route | string | modelo da rota (texto puro) |
| status | integer | status HTTP |
| outcome | string | 22 valores da lista fechada (`docs/specs/chat-gateway/data-model.md`, AccessRecord); tradução em `messages.ts`; desconhecido mostrado pelo original (SC-009) |
| origin | string \| null | IP |
| occurrences | integer | repetições |
| source | string | `"api"` \| `"gateway"` ("API", "gateway"); desconhecido mostrado como veio |

`AccessRecordPage { token: GatewayToken, access_records: AccessRecord[] }` — forma da resposta do contrato.

## Entity: CutResult (resposta de `sharing_cut_all`)

| Field | Type | Description |
|-------|------|-------------|
| tunnel | `"stopped"` \| `"alreadyOff"` \| `"failed"` \| `"busy"` | resultado da parte túnel |
| tunnelManualCommand | string \| null | comando da research, Decision 5, quando `failed` |
| tokens | `"revoked"` \| `"failed"` | resultado da parte tokens |
| revokedTokens | integer \| null | `revoked_tokens` da API; `null` se falhou |
| cancelledGenerations | integer \| null | `cancelled_generations` da API; `null` se falhou |
| tokensErrorCode | string \| null | código de erro da API ou local (FR-032) |
| complete | boolean | `true` só se as duas partes deram certo (inclui `alreadyOff`) |
| nothingToCut | boolean | `alreadyOff` e `revokedTokens == 0` (FR-016) |

## Entity: ExitPrompt (núcleo → interface, canal de `sharing_exit_watch`)

| Field | Type | Description |
|-------|------|-------------|
| kind | `"ask"` \| `"askUnconfirmed"` \| `"stopFailed"` | pergunta inicial, pergunta inicial com o estado do túnel não confirmado (mesmos botões; texto próprio, dec-054/dec-077) ou falha ao desligar |
| manualCommand | string \| null | só em `stopFailed` |

`ExitChoice` (entrada de `sharing_exit_decide`): `"stopAndExit"` \| `"exitWithoutStopping"` \| `"cancel"` \| `"retry"` \|
`"exitAnyway"`. Fechar o diálogo sem escolher (Esc, clique fora, botão de fechar) envia `"cancel"` nos dois tipos de `ExitPrompt`
(FR-042): o fechamento suspenso é liberado sem encerrar o app e sem alterar o túnel.

## Entity: Conversation (alteração)

Campo novo `gateway_token_id: integer | null` em `desktop/src-tauri/src/chat/types.rs:33` e `desktop/src/lib/chat.ts:25`
(`null` = conversa do app). Visão derivada na interface: `ConversationOrigin = { kind: "app" } | { kind: "external", tokenId,
label: string | null }`.
