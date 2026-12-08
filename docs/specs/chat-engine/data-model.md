# Data Model: Assistente do acervo na API (chat-engine)

**Feature**: `chat-engine` · **Plan**: [plan.md](plan.md) · **Research**: [research.md](research.md)

Persistência no Postgres da stack (FR-002), pela migração nova `src/artigo2md/store/migrations/0006_chat.sql`
(as anteriores são imutáveis: o runner confere o checksum, comentário de `0004_assistant.sql`). Identificadores em
inglês, comentários em português, mesmo estilo de `0004`/`0005`. Todas as tabelas e colunas abaixo são **novas**
(decisão desta feature); as referências a tabelas existentes (`projects`, `documents`, `jobs`, `chunks`) usam os nomes
de `0001_initial.sql` e `0005_document_index.sql`.

## Entity: Conversation (`chat_conversations`)

| Campo | Tipo | Regra |
|-------|------|-------|
| `id` | bigint identity PK | |
| `project_id` | bigint NULL, FK `projects(id)` ON DELETE CASCADE | `NULL` = escopo "todos os projetos"; não nulo = escopo de um projeto (FR-001, FR-034) |
| `title` | text NOT NULL | 1 a 200 caracteres após `btrim` `[PROPOSTA — a validar na implementação]`; padrão "Nova conversa" quando omitido |
| `mode` | text NOT NULL | `full` \| `read_only` (FR-026); CHECK; fixado na criação, nenhuma rota nem operação do store o altera |
| `created_at` | timestamptz NOT NULL DEFAULT now() | |
| `updated_at` | timestamptz NOT NULL DEFAULT now() | atualizado a cada mensagem gravada (ordem da lista) |

- Índice `(project_id, updated_at DESC, id DESC)` para a lista.
- Excluir o projeto remove as conversas dele em cascata (FR-034); conversas de escopo "todos" (`project_id NULL`) não
  são tocadas.
- Totais de custo **não** são colunas: são calculados na leitura a partir das mensagens (Decision 12 da research),
  para não haver total divergente das mensagens.

## Entity: Message (`chat_messages`)

| Campo | Tipo | Regra |
|-------|------|-------|
| `id` | bigint identity PK | |
| `conversation_id` | bigint NOT NULL, FK `chat_conversations(id)` ON DELETE CASCADE | |
| `role` | text NOT NULL | `user` \| `assistant` (mesmos papéis de `llm.types.Message`) |
| `content` | text NOT NULL | pergunta, ou texto da resposta idêntico ao transmitido (FR-005); vazio permitido só em `assistant` não concluída |
| `status` | text NOT NULL | `generating` \| `completed` \| `interrupted` \| `error` \| `incomplete` (FR-003); `user` é sempre `completed` |
| `status_reason` | text NULL | motivo de `incomplete`/`interrupted`/`error` (tabela da Decision 16; código do `LLMError` em `error`) |
| `error_message` | text NULL | explicação em português (`llm.errors.MESSAGES` ou texto próprio) (FR-032) |
| `provider` | text NULL | `anthropic` \| `ollama` (`ProviderId`); só em `assistant` |
| `model` | text NULL | id do modelo usado (`^[A-Za-z0-9._:-]{1,128}$`, regra de `assistant.py`) |
| `finish_reason` | text NULL | valor de `FinishReason` da última chamada |
| `provider_finish_reason` | text NULL | |
| `usage` | jsonb NULL | lista de `TokenUsage` por chamada ao provedor (campos de `llm.types.TokenUsage`) |
| `cost_status` | text NULL | `computed` \| `unknown` \| `unavailable` \| `local_zero` (derivado, Decision 12) |
| `cost_amount_usd` | numeric NULL | só em `computed` e `local_zero` (= 0) |
| `cost_calls` | jsonb NULL | lista de `MessageCost` por chamada (`status`, `amount_usd`, `breakdown`, `price_source_url`, `price_recorded_on`, `price_tier`) |
| `annotations` | jsonb NULL | resultado da conferência (forma em [contracts/chat-http.md](contracts/chat-http.md), `Annotations`) (FR-016, FR-018) |
| `notices` | jsonb NOT NULL DEFAULT `'[]'` | lista de `{code, message}` (avisos, tabela em `chat-http.md`) |
| `tool_rounds` | integer NOT NULL DEFAULT 0 | rodadas de ferramenta usadas na resposta |
| `created_at` | timestamptz NOT NULL DEFAULT now() | |
| `finished_at` | timestamptz NULL | preenchido ao sair de `generating` |

- Ordem: `(conversation_id, id)`.
- Índice único parcial `(conversation_id) WHERE status = 'generating'`: no máximo uma geração por conversa (FR-007).
- CHECKs: `role`, `status`, `cost_status` nas listas; `cost_amount_usd IS NULL OR cost_status IN ('computed',
  'local_zero')`; `status <> 'generating' OR role = 'assistant'`.

### State transitions (resposta do assistente)

```text
generating ──end_turn/stop_sequence──────────────▶ completed
generating ──max_tokens/refusal/limite de rodadas─▶ incomplete
generating ──cancelamento/desconexão/queda da API─▶ interrupted
generating ──LLMError/context_exceeded────────────▶ error
```

Estados finais não mudam mais. A pergunta do usuário nasce `completed` e é gravada antes da primeira chamada ao
provedor (nunca é perdida por falha do provedor).

## Entity: RetrievedPassage (`chat_passages`)

Retrato do trecho no momento da recuperação (FR-015). Sem FK para `chunks`/`documents`: o registro sobrevive à
reindexação e à remoção do documento, e a citação indica a mudança (Edge Case "Documento citado foi reindexado").

| Campo | Tipo | Regra |
|-------|------|-------|
| `id` | bigint identity PK | |
| `conversation_id` | bigint NOT NULL, FK `chat_conversations(id)` ON DELETE CASCADE | |
| `ref` | integer NOT NULL | sequencial na conversa, a partir de 1; UNIQUE `(conversation_id, ref)` |
| `chunk_id` | bigint NOT NULL | `chunks.id` na hora; UNIQUE `(conversation_id, chunk_id)` (mesmo trecho reaproveita a `ref`) |
| `run_id` | bigint NOT NULL | `chunks.run_id` (versão indexada; base do vizinho e de "mudou") |
| `ordinal` | integer NOT NULL | `chunks.ordinal` |
| `project_id` | bigint NOT NULL | |
| `project_name` | text NOT NULL | nome do projeto na hora |
| `document_id` | bigint NOT NULL | |
| `document_name` | text NOT NULL | último componente de `documents.path` (mesma regra de `http-index.md`) |
| `page_kind` | text NOT NULL | `page` \| `range` \| `unknown` |
| `page_start`, `page_end` | integer NULL | nulos quando `unknown`; mesmo CHECK de `chunks_pages_check` (nunca deduzidos, FR-017) |
| `text` | text NOT NULL | texto como recuperado |
| `outdated`, `document_absent` | boolean NOT NULL | indicadores da busca na hora (FR-009) |
| `source_message_id` | bigint NOT NULL, FK `chat_messages(id)` ON DELETE CASCADE | resposta em que foi recuperado |
| `retrieved_at` | timestamptz NOT NULL DEFAULT now() | |

**Estado atual do documento** (calculado na leitura, não gravado): `deleted` (documento não existe mais), `absent`
(`index_documents.absent_at` não nulo), `changed` (`index_documents.active_run_id` diferente de `run_id`) ou `current`.

**Exclusão de projeto**: conversas de escopo do projeto somem em cascata (FR-034). Em conversas de escopo "todos", os
retratos de trechos do projeto excluído **ficam** (o texto já foi mostrado ao usuário naquela conversa) e a citação
indica `deleted`; apagar a conversa os remove (US2, cenário 4).

## Entity: Citation (`chat_citations`)

| Campo | Tipo | Regra |
|-------|------|-------|
| `id` | bigint identity PK | |
| `message_id` | bigint NOT NULL, FK `chat_messages(id)` ON DELETE CASCADE | resposta do assistente |
| `ref` | integer NOT NULL | número escrito no marcador `[ref:N]` |
| `passage_id` | bigint NULL, FK `chat_passages(id)` ON DELETE CASCADE | preenchido só quando a `ref` existe na conversa |
| `status` | text NOT NULL | `verified` \| `unverified`; CHECK `(status = 'verified') = (passage_id IS NOT NULL)` |
| `span_start`, `span_end` | integer NOT NULL | posição do marcador no `content` (code points; `span_start < span_end`) |

## Entity: ToolInvocation (`chat_tool_calls`)

| Campo | Tipo | Regra |
|-------|------|-------|
| `id` | bigint identity PK | |
| `message_id` | bigint NOT NULL, FK `chat_messages(id)` ON DELETE CASCADE | |
| `round` | integer NOT NULL | 1..limite de rodadas |
| `call_id` | text NOT NULL | `ToolCall.call_id` do provedor |
| `name` | text NOT NULL | nome pedido pelo modelo (mesmo se inválido) |
| `arguments` | jsonb NOT NULL | argumentos como recebidos (objeto, garantido pela camada de LLM) |
| `outcome` | text NOT NULL | `ok` \| `invalid_arguments` \| `unknown_tool` \| `not_allowed` \| `failed` \| `skipped_limit` |
| `result` | jsonb NULL | resultado enviado ao modelo (já cortado no teto) — base da conferência de números; a conferência separa, pela ferramenta de origem (`name`, com `outcome = ok`), o numeral estruturado (`get_collection_stats`, `coverage` de `search_passages`), que verifica, do texto de trechos (`passages[].text`), que nunca verifica (FR-018) |
| `truncated` | boolean NOT NULL DEFAULT false | o resultado foi cortado (FR-031) |
| `created_at` | timestamptz NOT NULL DEFAULT now() | |

`arguments` e `result` são conteúdo: ficam só no banco local, nunca em log (FR-028).

## Entity: ActionProposal (`chat_proposals`)

| Campo | Tipo | Regra |
|-------|------|-------|
| `id` | bigint identity PK | |
| `conversation_id` | bigint NOT NULL, FK `chat_conversations(id)` ON DELETE CASCADE | |
| `message_id` | bigint NOT NULL, FK `chat_messages(id)` ON DELETE CASCADE | resposta que a propôs |
| `kind` | text NOT NULL | `convert` \| `reprocess` (FR-021) |
| `document_id` | bigint NOT NULL | sem FK: documento removido faz a confirmação falhar na revalidação, sem apagar o registro |
| `document_name` | text NOT NULL | retrato na hora da proposta |
| `project_id` | bigint NOT NULL | projeto do documento na hora |
| `engine` | text NOT NULL | um de `models.REQUESTED_ENGINES` (`auto`, `docling`, `pymupdf`, `mineru`, `markitdown`); padrão `auto` |
| `reason` | text NOT NULL | motivo dado pelo modelo, 1 a 500 caracteres `[PROPOSTA — a validar na implementação]` |
| `status` | text NOT NULL | `pending` \| `confirmed` \| `declined` \| `failed` |
| `job_id` | bigint NULL, FK `jobs(id)` ON DELETE SET NULL | job criado na confirmação |
| `failure_code` | text NULL | código da recusa (ex.: `active_job_exists`, `project_archived`, `not_found`, `out_of_scope`) |
| `failure_message` | text NULL | explicação em português |
| `created_at` | timestamptz NOT NULL DEFAULT now() | |
| `decided_at` | timestamptz NULL | instante da confirmação, recusa ou falha |

CHECKs: `kind`, `status`, `engine` nas listas; `reason` com 1 a 500 caracteres. `status = 'confirmed'` ⇒ `job_id IS NOT NULL`
vale **na gravação**, aplicado por gatilho (`chat_proposals_require_job`) e não por CHECK: a exclusão do documento remove o
job em cascata e `ON DELETE SET NULL` deixa a proposta `confirmed` sem `job_id`, o que um CHECK recusaria, impedindo a
exclusão do documento (implementação em `0006_chat.sql`, tarefa 2.1).

### Validação ao propor (FR-021, FR-022)

- conversa em modo `full` (em `read_only` a ferramenta nem é oferecida, FR-026);
- documento existe e pertence ao escopo (o projeto da conversa ou, em "todos", um projeto ativo);
- projeto do documento ativo;
- `convert` exige documento sem resultado de conversão (`DocumentStatus.last_result` nulo); `reprocess` exige documento
  com resultado (FR-021; a rota manual cria o mesmo job nos dois casos, a diferença é rótulo e validação ao propor);
- `engine` é um de `models.REQUESTED_ENGINES` (`auto` por padrão) e é repassado ao job na confirmação (FR-021);
- até 3 propostas por resposta (research, Decision 13).

Falha → resultado de erro da ferramenta ao modelo, nenhuma proposta gravada (US5, cenário 5).

### State transitions

```text
pending ──confirm, revalidação ok, job criado──▶ confirmed   (job_id gravado na mesma transação)
pending ──confirm, revalidação ou create_job recusados──▶ failed (failure_code/message)
pending ──decline──▶ declined
confirmed ──confirm──▶ confirmed (idempotente: mesmo job_id, FR-029)
declined ──decline──▶ declined (idempotente)
confirmed/failed ──decline──▶ 409 invalid_transition
declined/failed ──confirm──▶ 409 invalid_transition
```

A proposta não expira (FR-022). O estado do job depois da confirmação (`pending`, `failed` por fila fora, etc.) é lido
de `jobs` na hora da consulta e devolvido junto da proposta; a proposta não copia o estado do job.

## Repositório (`artigo2md.store`)

Operações novas na `StoreSession`/`Store` (delegadas como as atuais, `_OPERATIONS` em `repository.py`) e no
`tests/fake_store.py`, com cenários em `tests/test_fake_store_parity.py` (o teste compara o fake com o `Store` real,
conforme o docstring dele):

| Operação | Efeito |
|----------|--------|
| `create_conversation(project_id, title, mode)` | `ProjectNotFoundError` se o projeto não existe; `ProjectArchivedError` se arquivado; `title` omitido = "Nova conversa" |
| `list_conversations(project_id, include_all_scope, limit, offset)` | por `updated_at DESC, id DESC`; sem `project_id` lista todas; com ele, as do projeto e, só com `include_all_scope`, também as de escopo "todos" |
| `get_conversation(conversation_id)` / `delete_conversation(conversation_id)` | `ConversationNotFoundError`; a conversa traz `project_name` (nulo no escopo "todos") |
| `add_user_message` / `start_assistant_message` / `finish_assistant_message` / `get_message` | gravação da pergunta (`completed`), abertura `generating` (viola o índice parcial → `GenerationActiveError`) e fechamento final (estado final não muda: `ChatMessageStateError`) |
| `interrupt_stale_generations(exclude_message_ids)` | Decision 15 da research: `interrupted`, `status_reason = api_restarted`, custo `unavailable` |
| `list_messages(conversation_id, limit, offset)` | com citações (cada uma com o trecho e o `document_state`), avisos e custo |
| `record_passages(conversation_id, message_id, passages)` | `passages` = `PassageInput(chunk_id, outdated, document_absent)`: os indicadores vêm da busca na hora (categoria do documento), o store lê `chunks`/`documents`/`projects` e grava os retratos, devolvendo um `RetrievedPassage` por item (reaproveita a `ref` existente) |
| `list_passages(conversation_id, refs)` / `get_passage_by_ref(conversation_id, ref)` / `get_neighbor_chunk(run_id, ordinal, direction)` | retrato com `document_state` calculado na leitura; vizinho da MESMA run, `None` nos extremos e com a run removida |
| `record_tool_call(...)` / `list_tool_results(conversation_id, message_id)` | base da conferência de números (devolve também `name` e `outcome`, para separar numeral estruturado de texto de trecho) |
| `record_citations(message_id, citations)` | substitui as citações da resposta (idempotente); `verified` só aponta para trecho da mesma conversa |
| `create_proposal(...)` / `get_proposal` / `list_proposals` / `decline_proposal` / `confirm_proposal(conversation_id, proposal_id)` | máquina de estados acima; `confirm_proposal` devolve `ProposalConfirmation` (proposta, job, `job_created`, `document_path`) e a publicação é feita depois do COMMIT por `api/chat/proposals.py` |
| `conversation_cost_totals(conversation_id)` | soma `computed` e conta os demais estados |
