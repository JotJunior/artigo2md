# Data Model: Camada única de LLM do assistente (llm-providers)

**Feature**: `llm-providers` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md) | **Research**: [research.md](research.md)

Identificadores em inglês; descrições em português. Tipos Python em `src/artigo2md/llm/types.py` (dataclasses
imutáveis); tabelas em `src/artigo2md/store/migrations/0004_assistant.sql`. Tudo aqui é
**[PROPOSTA — a validar na implementação]**, salvo os campos marcados com a fonte externa de origem.

## Entity: ProviderId / ProviderKind

| Valor | Tipo | Destino permitido (FR-011) |
|-------|------|----------------------------|
| `anthropic` | `remote` | `https://api.anthropic.com/v1/messages` (research D2) |
| `ollama` | `local` | `http://host.docker.internal:<porta>`, porta 11434 por padrão ou a configurada (`ARTIGO2MD_OLLAMA_PORT`, 1 a 65535; research D7, dec-047); o host nunca é configurável |

## Entity: ModelCapabilities

| Campo | Tipo | Regra |
|-------|------|-------|
| `model` | str | id do modelo |
| `tools` | `supported` \| `unsupported` \| `unknown` | Anthropic: `supported`. Ollama: `capabilities` de `/api/show` contendo `"tools"` → `supported`; sem `"tools"` → `unsupported`; falha da leitura ou campo ausente → `unknown` (confirmado no código oficial em 2026-12-02; research D8) |
| `streaming` | `supported` | os dois provedores (research D2, D8) |

Pedido com ferramentas para modelo `unsupported` ou `unknown` → `LLMError(tools_not_supported)` (FR-014).

## Entity: GenerationRequest

| Campo | Tipo | Regra |
|-------|------|-------|
| `system` | str \| None | só texto |
| `messages` | list[Message] | ≥ 1; papéis `user`/`assistant`; última mensagem `user` ou resultado de ferramenta |
| `tools` | list[ToolDefinition] | opcional |
| `max_tokens` | int | 1..limite do modelo; padrão 4 096 (research D2) |
| `stream` | bool | escolhe o modo |

Não há `temperature`, `top_p` nem `top_k` (removidos na versão `2026-10-21`, research D2). Campo extra é recusado.

### Message

| Campo | Tipo | Regra |
|-------|------|-------|
| `role` | `user` \| `assistant` | |
| `content` | list[ContentPart] | só `TextPart`, `ToolCallPart` (assistant) e `ToolResultPart` (user) |

`TextPart{text: str}`; `ToolCallPart{call_id, name, arguments: dict}`; `ToolResultPart{call_id, content: str,
is_error: bool}`. Qualquer outro tipo (imagem, documento, bytes) → `LLMError(non_text_content)` antes de qualquer
conexão (FR-011).

### ToolDefinition

| Campo | Tipo | Regra |
|-------|------|-------|
| `name` | str | `^[a-zA-Z0-9_-]{1,64}$` (regra do projeto) |
| `description` | str | |
| `input_schema` | dict | JSON Schema (objeto) |

## Entity: ResponseEvent (streaming) e GenerationResult (sem streaming)

| Evento | Campos | Quando |
|--------|--------|--------|
| `TextDelta` | `text` | cada `text_delta` (Anthropic) ou `message.content` não vazio (Ollama) |
| `ToolCall` | `call_id`, `name`, `arguments: dict` | só com os argumentos completos e JSON válido (FR-010) |
| `Final` | `finish_reason`, `provider_finish_reason`, `usage: TokenUsage`, `cost: MessageCost`, `error: LLMError \| None` | sempre o último evento |

`GenerationResult` = texto concatenado + lista de `ToolCall` + os campos de `Final`. Texto e uso equivalem aos do
streaming (FR-007, SC-003).

### finish_reason

| Valor | Origem |
|-------|--------|
| `end_turn` | Anthropic `end_turn`; Ollama `done_reason: stop` (research D8) |
| `max_tokens` | Anthropic `max_tokens` (corte por saída; texto parcial entregue) |
| `stop_sequence`, `pause_turn`, `refusal` | Anthropic, mesmo nome (research D2) |
| `tool_use` | Anthropic `tool_use`; Ollama com `tool_calls` na resposta final |
| `context_exceeded` | Anthropic `model_context_window_exceeded` |
| `cancelled` | cancelamento pelo consumidor (FR-008) |
| `error` | `Final.error` preenchido |
| `other` | valor sem correspondência; original em `provider_finish_reason` |

## Entity: TokenUsage

| Campo | Tipo | Fonte |
|-------|------|-------|
| `completeness` | `complete` \| `partial` \| `absent` | `complete` só com o uso final (Anthropic `message_delta` final + `message_stop`; Ollama `done: true`) |
| `input_tokens` | int \| None | Anthropic `usage.input_tokens`; Ollama `prompt_eval_count` |
| `output_tokens` | int \| None | Anthropic `usage.output_tokens`; Ollama `eval_count` |
| `cache_read_input_tokens` | int \| None | Anthropic |
| `cache_creation_input_tokens` | int \| None | Anthropic |
| `cache_creation_5m_tokens` / `cache_creation_1h_tokens` | int \| None | Anthropic `usage.cache_creation` (confirmado em S4 em 2026-12-02; research D4) |
| `service_tier`, `speed`, `inference_geo` | str \| None | Anthropic `usage` (confirmado em S4 em 2026-12-02); só para a regra de custo: `computed` exige `service_tier` standard/nulo, `speed` standard/nulo e `inference_geo` nulo ou `global` (research D4) |

Em `partial`, os números são só os já recebidos; nenhum é derivado (FR-017).

## Entity: MessageCost

| Campo | Tipo | Regra |
|-------|------|-------|
| `status` | `computed` \| `unknown` \| `unavailable` \| `local_zero` | FR-015..FR-018 |
| `amount_usd` | str (decimal) \| None | preenchido em `computed` e `"0"` em `local_zero` |
| `breakdown` | list[CostLine] | em `computed`: uma linha por categoria com tokens > 0 |
| `price_source_url`, `price_recorded_on` | str | da entrada de preço usada |
| `price_tier` | str | ex.: `prompt_up_to_100000` |

`CostLine{category, tokens, usd_per_mtok, amount_usd}`; categorias `input`, `cache_write_5m`, `cache_write_1h`,
`cache_read`, `output`.

Estados:
- `computed`: uso `complete`, modelo na tabela, sem escrita de cache sem divisão, campos de nível de serviço dentro da
  regra (research D4).
- `unknown`: modelo fora da tabela ou qualquer regra de segurança da research D4 não satisfeita.
- `unavailable`: uso `partial` ou `absent`.
- `local_zero`: provedor `ollama`.

## Entity: PriceEntry (`src/artigo2md/llm/pricing.json`)

| Campo | Tipo | Regra |
|-------|------|-------|
| `model` | str | id exato (research D3) |
| `tiers` | list[PriceTier] | ≥ 1; faixas contíguas e sem sobreposição |
| `currency` | `USD` | S1 usa "$ / MTok" |
| `source_url` | str | obrigatório, `https://` |
| `recorded_on` | data ISO | obrigatório |

`PriceTier{max_prompt_tokens: int | None, input, cache_write_5m, cache_write_1h, cache_read, output}` (preços em texto
decimal por MTok). `max_prompt_tokens` nulo = sem teto. Os valores iniciais estão na research D4 (fonte S1, lida em
2026-12-02). O arquivo tem `schema_version: 1`; entrada inválida faz a carga falhar e o custo de todo modelo vira
`unknown`, sem derrubar a API.

## Entity: CredentialVault (memória da API)

| Campo | Tipo | Regra |
|-------|------|-------|
| `_key` | str \| None | nunca serializado, logado nem exposto por `repr` |
| `delivered_at` | datetime \| None | |
| `suffix` | str \| None | 4 últimos caracteres (research D12) |

Operações: `deliver(key)`, `clear()`, `status() -> {present, suffix, delivered_at}`, `snapshot() -> str | None`.
Estados: `not_delivered` → `present` (deliver) → `not_delivered` (clear ou reinício da API).

## Entity: KeychainEntry (app)

Serviço `artigo2md`, conta `anthropic-api-key` (research D5). Operações do app: guardar (normaliza e recusa vazia),
substituir, remover, consultar (`present`, `suffix`). O valor nunca vai à interface Svelte.

## Entity: AssistantSettings (tabela `assistant_settings`)

| Coluna | Tipo | Regra |
|--------|------|-------|
| `id` | smallint PK | `CHECK (id = 1)` (linha única) |
| `provider` | text | `CHECK (provider IN ('anthropic','ollama'))` |
| `remote_model` | text | não vazio |
| `local_model` | text NULL | |
| `updated_at` | timestamptz | |

Sem linha: provedor `anthropic`, modelo `claude-haiku-5-5` (FR-025). Nunca muda sozinho em falha (FR-025).

## Entity: NoticeAcceptance (tabela `assistant_notice_acceptances`)

| Coluna | Tipo | Regra |
|--------|------|-------|
| `id` | bigint identity PK | |
| `notice_version` | integer | `> 0` |
| `accepted_at` | timestamptz | |

Aceito ⇔ existe linha com `notice_version = NOTICE_VERSION` (constante em `src/artigo2md/llm/notice.py`). Erro de
leitura = não aceito (FR-006). O conteúdo mínimo do aviso (o que sai e o que não sai) fica no mesmo módulo, com a
versão.

## Entity: LocalProviderProbe (API) e OllamaDiagnosis (app)

`LocalProviderProbe{reachable: bool, version: str | None, models: list[str], checked_at}` (sonda do container,
research D7).

`OllamaDiagnosis{state, port: int, models: list[LocalModel], runtime: RuntimeKind | None, container_reachable: bool | None, stack_query_failed: bool}`
(`stack_query_failed` = a consulta à stack falhou; o resultado local continua válido e a interface mostra "Não foi possível consultar o assistente da stack.");
`state` ∈ `not_installed`, `installed_stopped`, `running_no_models`, `ready`, `unreachable` (FR-019).
`LocalModel{name, tools: supported|unsupported|unknown, streaming: supported}`.
`port` é a porta consultada em `127.0.0.1` (a configurada pelo usuário; padrão 11434). `OllamaPortView{port, default_port, editable}` é a saída de `assistant_ollama_port_get`/`_set` (`editable` é falso sem `stack/.env`). `AssistantConfig.ollama_port` (API) vem de `ARTIGO2MD_OLLAMA_PORT` (ausente, vazia ou inválida = 11434).

## Entity: Availability

| Campo | Tipo | Regra |
|-------|------|-------|
| `provider` | `anthropic` \| `ollama` | escolha persistida |
| `state` | `ready` \| `unavailable` | |
| `missing` | list[str] | subconjunto de `credential_not_delivered`, `notice_not_accepted`, `local_provider_not_ready`, `local_provider_unreachable_from_runtime`, `settings_unreadable` |
| `message` | str | português |

`credential_not_delivered` cobre "chave ausente" e "chave não entregue à API" (a API só sabe se tem a chave em memória; o app distingue as duas pelo Keychain, `assistant_key_status`; FR-023, tarefa 1.5). Remoto pronto ⇔ chave entregue e aviso aceito. Local pronto ⇔ sonda `reachable` e modelo local escolhido presente na
lista.

## Entity: LLMError

| `code` | Mensagem (pt) — resumo | Repete? |
|--------|------------------------|---------|
| `key_rejected` | chave recusada pelo provedor (401 `authentication_error`) | não |
| `notice_not_accepted` | aviso não aceito | não |
| `key_missing` | chave ausente / não entregue à API | não |
| `no_connection` | sem conexão | não |
| `rate_limited` | limite atingido (429 `rate_limit_error`; `retry_after_s` quando há cabeçalho) | não |
| `insufficient_credit` | conta sem saldo (402 `billing_error`; CHK034) | não |
| `permission_denied` | chave sem permissão (403 `permission_error`; CHK034) | não |
| `provider_overloaded` | serviço sobrecarregado (529 `overloaded_error`; CHK034) | não |
| `context_exceeded` | contexto excedido (research D2) | não |
| `interrupted` | geração interrompida | não |
| `local_unavailable` | provedor local indisponível | não |
| `tools_not_supported` | modelo sem suporte a ferramentas | não |
| `invalid_tool_call` | chamada de ferramenta inválida | não |
| `timeout` | tempo esgotado | não |
| `provider_error` | erro do provedor (demais códigos de S6 fora desta tabela, mensagem mascarada) | não |
| `non_text_content` | conteúdo não textual recusado | não |
| `request_too_large` | pedido acima do teto de texto ou de `max_tokens` (plan, SEC-04) | não |

A camada nunca repete pedido nem troca de provedor (FR-009). `invalid_tool_call` guarda o texto bruto só para o
logger de diagnóstico (FR-012).
