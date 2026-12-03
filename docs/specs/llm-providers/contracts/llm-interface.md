# Contrato: interface única de provedor (`artigo2md.llm`)

**[VALIDADO — implementado e testado na `llm-providers`; mudanças entram pela spec da feature consumidora (CHK027, decisão do operador em 2026-12-03)]** Interface Python consumida pela futura `chat-engine` dentro da API. Os
tipos estão em [data-model.md](../data-model.md). Os contratos externos (Anthropic, Ollama) usados pelos adaptadores
estão na [research.md](../research.md), Decisions 2 e 8, com fonte.

## Protocolo `LLMProvider`

```python
class LLMProvider(Protocol):
    provider_id: ProviderId

    async def capabilities(self, model: str) -> ModelCapabilities: ...  # assíncrono: o Ollama consulta /api/show
    async def generate(self, request: GenerationRequest, *, model: str) -> GenerationResult: ...
    def stream(self, request: GenerationRequest, *, model: str) -> Generation: ...


class Generation(Protocol):
    def __aiter__(self) -> AsyncIterator[ResponseEvent]: ...
    async def cancel(self) -> None: ...  # idempotente; o último evento passa a ser Final(cancelled)
```

Regras comuns (valem para `AnthropicProvider`, `OllamaProvider` e `FakeProvider`):

1. Validação antes de qualquer conexão: conteúdo só textual (FR-011), ferramentas com suporte (FR-014), `max_tokens`
   no limite. Falha → `Final(error=...)` no streaming ou `LLMError` levantado no `generate`.
2. Portões do remoto antes de abrir conexão: aviso aceito e chave presente (FR-005). Ordem: aviso, depois chave.
3. `stream` entrega `TextDelta` assim que chega, `ToolCall` só com argumentos completos e válidos, e sempre termina
   com exatamente um `Final` (FR-007, FR-010).
4. `generate` consome o mesmo fluxo e monta o `GenerationResult` (equivalência entre os modos, SC-003). Com
   `request.stream=False` pede a resposta única ao provedor e a converte nos mesmos eventos. Qualquer `Final.error` vira
   `LLMError` levantado (o texto parcial só existe no `stream`).
5. Cancelamento fecha a resposta HTTP e libera a conexão. O `Final(cancelled)` traz uso `partial` ou `absent` e custo
   `unavailable` (FR-008, FR-017).
6. Nenhuma nova tentativa e nenhuma troca de provedor dentro da camada (FR-009).
7. Cada `Generation` tem o próprio estado (snapshot da chave, acumuladores, custo). Gerações simultâneas não
   compartilham nada mutável (FR-007).

## Fábrica

```python
def build_provider(settings: AssistantSettings, deps: LLMDeps) -> LLMProvider
```

`LLMDeps` reúne `CredentialVault`, leitor de aceite, tabela de preços, cliente `httpx.AsyncClient` (injetável nos
testes) e tempos-limite. A fábrica só cria cliente para os destinos fixos da research (D2, D7); não há endereço
configurável (FR-011), só a porta do Ollama (`LLMDeps.ollama_port`, 1 a 65535, padrão 11434; FR-030, dec-047), validada
pelo adaptador antes de qualquer conexão (`ValueError`). O cliente é criado com `trust_env=False` e `follow_redirects=False` (plan, SEC-02).

Tetos (plan, SEC-03/SEC-04): texto total do pedido até `ARTIGO2MD_LLM_MAX_REQUEST_CHARS` (padrão 200 000);
`max_tokens` até o teto configurado (padrão 16 384); linha lida até 1 MiB; resposta até 16 MiB. Pedido acima do teto →
`LLMError(request_too_large)` antes da conexão; resposta acima → `provider_error` (remoto) ou `local_unavailable`
(local).

## Mapeamento Anthropic → formato único (research D2)

| Entrada (SSE) | Saída |
|---------------|-------|
| `message_start` | guarda `usage` inicial |
| `content_block_start` tipo `tool_use` | abre acumulador com `id` e `name` |
| `content_block_delta` / `text_delta` | `TextDelta(text)` |
| `content_block_delta` / `input_json_delta` | concatena `partial_json` no acumulador |
| `content_block_stop` de bloco `tool_use` | `json.loads` do acumulado: objeto → `ToolCall`; falha ou não-objeto → `Final(error=invalid_tool_call)` |
| `message_delta` | `stop_reason` e `usage` cumulativo |
| `message_stop` | `Final` com uso `complete` e custo calculado |
| `ping` | ignorado (zera o relógio de leitura) |
| `event: error` | `Final(error=...)` mapeado pelo `type` |
| fim do fluxo sem `message_stop` | `Final(error=interrupted)`, uso `partial`/`absent` |

HTTP antes do fluxo: 401 → `key_rejected`; 402 → `insufficient_credit`; 403 → `permission_denied`; 429 → `rate_limited`
(+ `retry-after`); 529 → `provider_overloaded`; demais → `provider_error`; falha de
rede ao conectar → `no_connection`; estouro de tempo → `timeout`. Mensagem do provedor sempre mascarada (FR-012).

## Mapeamento Ollama → formato único (research D8)

| Entrada (`/api/chat`, um JSON por linha) | Saída |
|------------------------------------------|-------|
| `message.content` não vazio | `TextDelta` |
| `message.tool_calls[]` | `ToolCall(call_id="local-<n>", name, arguments)`; `arguments` que não seja objeto → `invalid_tool_call` |
| `done: true` | `Final`, uso de `prompt_eval_count`/`eval_count`, custo `local_zero` |
| conexão recusada ou caída | `local_unavailable` (com instrução em português para iniciar o Ollama) |

## Provedor simulado (`tests/fake_llm.py`)

`FakeAnthropicServer` e `FakeOllamaServer` são `httpx.MockTransport` que reproduzem os formatos acima (sequências de
eventos com pausas configuráveis, erros HTTP, queda no meio). A suíte de contrato (`tests/test_llm_contract.py`) roda
igual contra os dois (SC-005). Testes reais: `ARTIGO2MD_ANTHROPIC=1` (exige `ANTHROPIC_API_KEY` do operador, só no
ambiente do teste) e `ARTIGO2MD_OLLAMA=1` (FR-026).
