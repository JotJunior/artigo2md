# Contrato: comandos Tauri do chat e ponte para a interface

**[PROPOSTA — a validar na implementação]** Os **nomes de comandos, tipos da ponte e eventos do canal** abaixo são decisão desta feature (spec, "Regra de veracidade"); viram contrato validado quando cada seção ganhar a marca `> **Implementada**`. As **rotas HTTP** que cada comando chama NÃO são propostas: vêm de contratos já implementados e a coluna "Rota" cita a fonte. Núcleo Rust em `desktop/src-tauri/src/chat/` (módulo novo); interface em `desktop/src/lib/chat.ts` (único módulo que chama estes comandos, como `assistant.ts` faz para o assistente).

Fontes das rotas: `CH` = `docs/specs/chat-engine/contracts/chat-http.md`; `AS` = `docs/specs/llm-providers/contracts/assistant-http.md`; `PA` = `docs/specs/project-api/contracts/http-api.md`.

## Regras do núcleo (fontes: spec.md, "Contratos que esta feature consome"; `desktop-assistant.md`, "Regras do núcleo Rust"; código existente em `assistant/commands.rs` e `api_client/assistant.rs`)

- O token do app (`ARTIGO2MD_API_APP_TOKEN`) é lido por `stack::config::api_port_and_token` e enviado só pelo núcleo (`Authorization: Bearer`); nenhum comando devolve, registra ou aceita token; eventos do canal nunca o carregam. Sem token: o erro local `assistant_not_configured_error()` do núcleo, sem tocar a rede (padrão já implementado em `desktop/src-tauri/src/api_client/assistant.rs` e `assistant/commands.rs`).
- Todo comando passa por `state.logged(result)` (log mascarado) e devolve `AppError` com mensagem em português; falhas de transporte e códigos de `CH`/`AS` (`conversation_busy`, `assistant_unavailable`, `project_archived`, `invalid_transition`, `validation_failed`, `not_found`, `database_unavailable`, `index_test_scope`, `app_token_invalid`, `assistant_not_configured`) viram mensagem do catálogo (`lib/messages.ts`) ou a `message` pt-BR da API quando é código do contrato (FR-044). Todo `ErrorCode` novo entra em `ErrorCode::ALL` e em `ERROR_CODES` de `types.ts` (teste `contract.test.ts`).
- Argumentos chegam em camelCase (conversão padrão do Tauri); saídas em `snake_case` (mesma observação de `desktop-assistant.md`). Campos desconhecidos nas respostas da API são ignorados (`serde` sem `deny_unknown_fields`).
- Nenhum comando contém as palavras barradas pela guarda de nomes (`delete`, `remove`, `cancel`, `retry`, `reprocess`, `engine`, `history`, `events`, `stream`); o registro usa o prefixo `chat::commands::` e um teste novo fixa a lista fechada abaixo (research, Decision 3).

## Comandos (Svelte → Rust)

| Comando | Entrada | Saída | Rota (fonte) |
|---------|---------|-------|--------------|
| `conversation_list` | `{ projectId?: int, limit?: int, offset?: int }` | `{ conversations: Conversation[] }` | `GET /v1/conversations` (CH) |
| `conversation_create` | `{ projectId: int \| null, title?: string }` | `Conversation` | `POST /v1/conversations` com `mode = "full"` sempre; `title` omitido quando em branco (CH) |
| `conversation_get` | `{ conversationId: int }` | `Conversation` | `GET /v1/conversations/{id}` (CH) |
| `conversation_messages` | `{ conversationId: int, limit?: int, offset?: int }` | `{ messages: Message[] }` | `GET /v1/conversations/{id}/messages` (CH) |
| `conversation_drop` | `{ conversationId: int }` | `{ dropped: true }` | `DELETE /v1/conversations/{id}` (204; 409 `conversation_busy`) (CH) |
| `chat_send` | `{ conversationId: int, content: string, onEvent: Channel<ChatEvent> }` | `ChatSendEnd` | `POST /v1/conversations/{id}/messages`, lido em SSE (CH) |
| `chat_stop` | `{ conversationId: int }` | `{ cancelled: bool, message_id: int \| null }` | `POST /v1/conversations/{id}/cancel` (CH) |
| `proposal_confirm` | `{ conversationId: int, proposalId: int }` | `ActionProposal` | `POST .../proposals/{proposal_id}/confirm` (CH) |
| `proposal_decline` | `{ conversationId: int, proposalId: int }` | `ActionProposal` | `POST .../proposals/{proposal_id}/decline` (CH) |
| `assistant_availability_get` | — | `Availability` | `GET /v1/assistant/availability` (AS) |
| `assistant_notice_get` | — | `Notice` | `GET /v1/assistant/notice` (AS) |
| `assistant_notice_accept` | `{ version: int }` | `Notice` | `PUT /v1/assistant/notice-acceptance` (AS) |
| `assistant_provider_set` | `{ provider: "anthropic" \| "ollama" }` | `{ provider, remote_model, local_model }` | `PUT /v1/assistant/settings` preservando `remote_model` e `local_model`, serializado no núcleo junto de `assistant_local_model_set` (AS) |
| `document_pdf_probe` | `{ documentId: int }` | `{ available: bool, reason: PdfReason \| null }` | `GET /v1/documents/{document_id}` (PA) + verificação local |
| `document_pdf_read` | `{ documentId: int }` | bytes do PDF (`tauri::ipc::Response`) | `GET /v1/documents/{document_id}` (PA) + leitura local |

Reutilizados **sem mudança** (já registrados, `desktop-assistant.md`): `assistant_key_save`, `assistant_key_remove`, `assistant_key_status`, `ollama_diagnose`, `ollama_guide`, `assistant_local_model_set`, `assistant_ollama_port_get`, `assistant_ollama_port_set`; e `list_projects` (projetos ativos para o escopo). `assistant_settings_get` é reutilizado com **um campo aditivo**: `{ provider, remote_model, local_model, notice_accepted }` (tarefa 11.4); `remote_model` é o valor devolvido por `GET /v1/assistant/settings`, lido ao montar a barra do assistente (FR-017).

### Tipos da ponte

- `Conversation`, `Message`, `ActionProposal`, `Annotations`: exatamente as representações de `CH` ("Representações"), em `snake_case`, sem campo próprio do app.
- `Availability`: `{ provider, state: "ready" | "unavailable", missing: string[], message, remote, local }` (AS, `GET /v1/assistant/availability`); `Notice`: `{ version, leaves_machine: string[], stays_local: string[], accepted, accepted_at }` (AS).
- `ChatEvent` (canal de `chat_send`): união etiquetada que espelha os cinco eventos de `CH` mais um evento de transporte local:

| `kind` | Payload | Origem |
|--------|---------|--------|
| `message_started` | `{ conversation_id, user_message_id, message_id, provider, model }` | evento SSE de mesmo nome (CH) |
| `text_delta` | `{ message_id, text }` | idem |
| `tool_round` | `{ message_id, round, calls: [{ name, outcome }] }` | idem; sem argumentos nem resultados |
| `proposal_created` | `{ proposal: ActionProposal }` | idem |
| `message_final` | `{ message: Message }` | idem; último evento |
| `transport_lost` | `{ reason: "connection_lost" \| "app_closing" }` | local: o fluxo terminou sem `message_final` (a API grava `interrupted`, CH "Desconexão do cliente") `[PROPOSTA]` |

  Eventos SSE desconhecidos e comentários `: keep-alive` são ignorados sem erro (FR-014).
- `ChatSendEnd`: `{ final_received: bool }`; a resolução do comando só ocorre no fim do fluxo. Erros HTTP **antes** de abrir o fluxo (400, 404, 409 `conversation_busy`, 409 `project_archived`, 422, 503 — CH, ordem de validação) rejeitam o comando com `AppError`, sem evento no canal.
- `PdfReason`: `"missing" | "unreadable" | "not_pdf" | "too_large" | "document_unknown"` `[PROPOSTA]`; senha e corrupção estrutural são detectadas pelo pdf.js na interface.

## Comportamento de `chat_send`

1. Valida a pergunta como `CH` exige (1 a 4000 caracteres após remover espaços das pontas, sem NUL, sem caractere de controle além de tabulação e quebra de linha; o limite está marcado `[PROPOSTA — a validar na implementação]` em `chat-http.md`, e o código usa `MAX_CONTENT_CHARS = 4000` em `src/artigo2md/api/routes/conversations.py`) — a validação **da interface** vem antes (FR-009); o núcleo repete a checagem barata e deixa a API como autoridade (422).
2. Abre o `POST` com cliente sem timeout total, só `read_timeout` (3 x 15 s: o servidor envia `: keep-alive` a cada 15 s, `chat-http.md`) mais prazo absoluto por geração e teto de tamanho de quadro e de buffer (estourou → `transport_lost`), sem proxy e sem redirecionamento (mesma configuração de `stream_client`); corpo `{"content": ...}`.
3. Para cada evento SSE reconhecido, `channel.send`; se o envio falhar (interface recarregada), **continua lendo até o fim** sem erro, para não interromper a geração (Q2).
4. Guarda o `JoinHandle` por `conversation_id` em `ChatState`, com **teto local de gerações simultâneas** (ponto de partida 4; acima disso, mensagem em português, sem teto de custo); uma segunda `chat_send` na mesma conversa antes do fim é recusada localmente com a mensagem de `conversation_busy` (a API também recusaria, 409).
5. Ao fechar o app, as conexões são encerradas (a API grava `interrupted`); nenhum `cancel` é enviado no fechamento.

## Comportamento de `document_pdf_probe` e `document_pdf_read`

Recebem **só** `documentId`. O núcleo obtém `path` por `GET /v1/documents/{document_id}` e aplica, nesta ordem: caminho absoluto; extensão `.pdf` sem diferenciar maiúsculas; existe e é arquivo regular (se for link simbólico, o destino canônico também termina em `.pdf`); tamanho até o teto (nova constante `MAX_PDF_BYTES` em `limits.rs`, valor a fixar na implementação); assinatura `%PDF`; a abertura é feita sem seguir link simbólico não confirmado e a checagem de tipo, tamanho e assinatura usa o **mesmo descritor** da leitura (sem janela entre verificar e ler). O `probe` não devolve bytes nem caminho; o `read` devolve os bytes em resposta binária. O `path` jamais sai do núcleo (nem em erro, nem em log). Documento desconhecido da API → `document_unknown` (404 de PA).

## Capacidades e CSP

Nenhuma permissão nova em `desktop/src-tauri/capabilities/default.json` (comandos do app não exigem) e **nenhum** plugin `fs`, `assetProtocol` ou rede para a interface (a spec, FR-043, proíbe enviar arquivo ou Markdown a serviço e telemetria; a ausência de `fs`, `assetProtocol` e rede na interface vem da CSP e das capabilities atuais). A CSP de produção muda **só** se o spike de T-pdf provar que o pdf.js precisa de `'self'` em `connect-src` (research, Decision 1); nesse caso a allowlist de `desktop/tests/security-config.test.ts` é ajustada de forma deliberada, mantendo a proibição de origem remota, `data:`, `unsafe-eval` e `*`.

## Fora deste contrato

Rotas, campos e códigos HTTP: `CH`, `AS`, `PA`. Texto do aviso: vem da API (`GET /v1/assistant/notice`); o app não o redefine (FR-038, FR-048). Comandos de chave e Ollama: `desktop-assistant.md`.
