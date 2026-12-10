# Data Model: desktop-chat (Phase 1)

**Feature**: `desktop-chat` | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

A feature **não cria tabela, coluna nem migração**: a persistência das conversas é da `chat-engine` (`chat_*` no Postgres da stack) e o app só lê e apaga por HTTP. Este arquivo descreve (1) as entidades da API que o app consome, só como espelho do contrato citado, e (2) o estado **local, em memória**, que a interface mantém. Nada aqui vai a disco, a log ou a serviço externo.

## Parte 1 — Entidades da API (espelho; fonte de verdade em `chat-http.md`)

Campos, tipos e estados vêm de `docs/specs/chat-engine/contracts/chat-http.md` ("Representações"); o app **ignora campos desconhecidos** e **não** valida nada além do necessário para exibir. Aqui só se registra o que o app usa.

| Entidade (spec) | Representação da API | Campos que o app lê | Observação do app |
|-----------------|----------------------|---------------------|-------------------|
| Conversa | `Conversation` | `id`, `project_id`, `project_name`, `title`, `mode`, `created_at`, `updated_at`, `generating`, `gateway_token_id` (inteiro ou nulo; não nulo = conversa externa, criada pelo gateway; aditivo, lido sem quebrar quando ausente) [reconciled:added 2026-12-10 evidence=desktop/src-tauri/src/chat/types.rs:46], `cost.{computed_usd, computed_messages, local_zero_messages, unknown_messages, unavailable_messages}` | `mode` é sempre `full` quando criada pelo app; `title` igual a `"Nova conversa"` = "sem título" (research, Decision 6) |
| Mensagem | `Message` | `id`, `role`, `content`, `status`, `status_reason`, `error`, `provider`, `model`, `cost.{status, amount_usd}`, `annotations`, `notices`, `proposals`, `created_at`, `finished_at` | `content` do assistente é conteúdo não confiável: texto simples |
| Citação / Cartão | `Annotations.citations[]` + `passage` | `ref`, `start`, `end`, `status`, `passage.{document_id, document_name, project_name, page_kind, page_start, page_end, text, outdated, document_absent, document_state}` | `passage = null` quando `status = unverified` |
| Numeral | `Annotations.numbers[]` | `start`, `end`, `text`, `status` | só `unverified` e `passage_text_only`; ambos exibidos "não conferido" |
| Proposta de ação | `ActionProposal` | `id`, `kind`, `document_id`, `document_name`, `engine`, `reason`, `status`, `failure`, `job`, `decided_at` | `reason` é texto do modelo (não confiável); `job` é `Job` de `http-api.md` |
| Aviso do Princípio I | resposta de `GET /v1/assistant/notice` | `version`, `leaves_machine`, `stays_local`, `accepted` | aceite por `version` |
| Disponibilidade | `GET /v1/assistant/availability` | `provider`, `state`, `missing[]`, `message` | indisponível é estado, não erro |
| Provedor | `GET`/`PUT /v1/assistant/settings` | `provider`, `remote_model`, `local_model` | global, não da conversa |
| Chave | comandos `assistant_key_*` | `present`, `suffix`, `delivered` | o valor da chave nunca chega à interface depois de salvo |
| Documento do PDF | `DocumentStatus` de `GET /v1/documents/{document_id}` | `path` (só no núcleo Rust) | a interface **nunca** recebe nem fornece o caminho |

## Parte 2 — Estado local da interface (`desktop/src/lib/chat.svelte.ts`) `[PROPOSTA — a validar na implementação]`

Nada abaixo é contrato de sistema externo; é o desenho do store.

### Entity: ConversationView

| Campo | Tipo | Regra |
|-------|------|-------|
| `conversation` | `Conversation` | último valor lido da API |
| `messages` | lista de `Message` | por `id` crescente; paginação por `limit`/`offset` (`chat-http.md`, 1..500) |
| `draft` | texto | preservado entre abas e conversas (FR-002, FR-045); apagado só após envio aceito |
| `scrollTop` | número | posição de rolagem preservada |
| `phase` | `idle \| sending \| streaming \| finishing \| error` | ver transições abaixo |
| `live` | `LiveMessage \| null` | mensagem em geração (texto acumulado, rodada de ferramenta) |
| `lastError` | `AppError \| null` | mensagem pt-BR do catálogo; não perde o rascunho |

### Entity: LiveMessage

| Campo | Tipo | Regra |
|-------|------|-------|
| `message_id` | inteiro | de `message_started` |
| `text` | texto | concatenação dos `text_delta` na ordem recebida (FR-010) |
| `tool_round` | inteiro \| null | última rodada vista; some em `message_final` (FR-011) |
| `proposals` | lista de `ActionProposal` | de `proposal_created` |
| `provider`, `model` | texto | de `message_started` |

### State transitions: `ConversationView.phase`

```text
idle --enviar (valida FR-009)--> sending
sending --message_started--> streaming
streaming --text_delta--> streaming            (acrescenta ao texto)
streaming --tool_round--> streaming            (mostra "Consultando o acervo, rodada N")
streaming --proposal_created--> streaming
streaming --message_final--> idle              (estado definitivo vem da Message; limpa tool_round)
streaming --parar (POST cancel)--> streaming   (aguarda message_final com status interrupted)
sending|streaming --falha de transporte--> error (texto parcial mantido; rascunho mantido)
error --enviar de novo--> sending
```

Trocar de conversa ou de aba **não** altera `phase` (Q2): o `Channel` continua escrevendo na `ConversationView` de origem. `chat.anyGenerating` é verdadeiro se alguma `phase` for `sending` ou `streaming` (barra de status, FR-003).

### Entity: PdfPanelState

| Campo | Tipo | Regra |
|-------|------|-------|
| `open` | booleano | painel ao lado da conversa na aba (Q4); pode ser fechado |
| `document_id` | inteiro \| null | só o id; nunca o caminho |
| `page` | inteiro >= 1 | `page_start` da citação; "página desconhecida" abre na 1; acima do total, vai à última (US7.2) |
| `zoom` | número | limites de interface (decisão do `plan`: 0,5 a 3,0, passo 0,25) `[PROPOSTA]` |
| `citation_ref` | inteiro \| null | cartão de origem, para mostrar `passage.text` ao lado |
| `state` | `loading \| ready \| missing \| corrupt \| password \| too_large \| error` | mensagem em português por caso (FR-035) |

Regras: só um painel por vez; abrir outro cartão troca `document_id` e `page` sem acumular documento carregado (o `PDFDocumentProxy` anterior é destruído); trocar para uma conversa sem relação com o documento fecha o painel (Edge Case da spec).

### Entity: ProposalCardState

| Campo | Tipo | Regra |
|-------|------|-------|
| `proposal` | `ActionProposal` | última resposta de confirmar/recusar ou da releitura das mensagens |
| `seen_at` | horário local | rótulo "visto às HH:MM" do status do `job` (Q5) |
| `busy` | booleano | impede duplo clique; a rota é idempotente (SC-010) |

Transições (as da API, `chat-http.md`): `pending -> confirmed | declined | failed`; botões só em `pending` de conversa `full`.
