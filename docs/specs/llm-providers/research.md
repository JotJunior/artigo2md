# Research: Camada única de LLM do assistente (llm-providers)

**Feature**: `llm-providers` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

Regra desta pesquisa (Princípio V): todo valor externo abaixo vem de uma fonte listada em "Fontes", lida em
2026-12-02. Onde a fonte não trouxe o dado, o texto diz "sem fonte" e a decisão de design trata a lacuna de forma
segura (recusa, "desconhecido" ou "indisponível"), nunca com valor presumido. Itens marcados **[a confirmar]** vieram
de um resumo da página e não do texto literal: a tarefa de implementação correspondente relê a fonte antes de usar o
dado; sem confirmação, vale o comportamento seguro descrito.

## Fontes (consultadas em 2026-12-02)

| Id | Fonte oficial | Usada para |
|----|---------------|------------|
| S1 | https://platform.claude.com/docs/en/about-claude/pricing | Preços do Claude Haiku, regra de preço por tamanho do prompt |
| S2 | https://platform.claude.com/docs/en/about-claude/models/overview | Id do modelo, janela de contexto, saída máxima, aposentadoria |
| S3 | https://platform.claude.com/docs/en/api/versioning | Valor do cabeçalho `anthropic-version` e mudanças da versão |
| S4 | https://platform.claude.com/docs/en/api/messages | Caminho `POST /v1/messages`, campos de `usage`, ids do Haiku 4.5 |
| S5 | https://platform.claude.com/docs/en/build-with-claude/streaming | Endereço completo, cabeçalhos, eventos SSE, uso cumulativo |
| S6 | https://platform.claude.com/docs/en/api/errors | Códigos HTTP e `type` dos erros, formato do erro, `retry-after` |
| S7 | https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons | Valores de `stop_reason` |
| S8 | https://platform.claude.com/docs/en/build-with-claude/prompt-caching | Soma dos tokens de entrada |
| S9 | https://github.com/anthropics/anthropic-sdk-python/blob/main/LICENSE e https://pypi.org/pypi/anthropic/json | Licença e dependências do SDK (alternativa descartada) |
| S10 | https://github.com/ollama/ollama/blob/main/LICENSE | Licença do Ollama |
| S11 | https://docs.ollama.com/faq | Endereço padrão do Ollama (`127.0.0.1`, porta `11434`) |
| S12 | https://github.com/ollama/ollama/blob/main/docs/api.md e https://docs.ollama.com/api/chat | Rotas `/api/chat`, `/api/tags`, `/api/show`, `/api/version`; campos de resposta |
| S13 | https://docs.ollama.com/macos, https://ollama.com/download/mac, https://docs.ollama.com/quickstart | Instalação, início e obtenção de modelo (guia) |
| S14 | https://docs.docker.com/desktop/features/networking/networking-how-tos/ e https://docs.docker.com/reference/cli/docker/container/run/ | `host.docker.internal` no Docker Desktop |
| S15 | https://docs.orbstack.dev/docker/network e https://docs.orbstack.dev/docker/host-networking | `host.docker.internal` no OrbStack |
| S16 | https://github.com/abiosoft/colima/blob/main/docs/FAQ.md, https://github.com/abiosoft/colima, https://lima-vm.io/docs/config/network/user/ | Colima e Lima (endereço do host) |
| S17 | https://crates.io/api/v1/crates/security-framework (e `.../3.7.0/dependencies`, e as páginas de cada dependência) | Versão e licenças do crate do Keychain |
| S18 | https://docs.rs/security-framework/latest/security_framework/passwords/index.html | Funções de senha genérica do Keychain |
| S19 | `METADATA` dos pacotes instalados no ambiente do projeto (versões iguais às de `uv.lock`) | Licenças de httpx e dependências |

## Decision 1: Cliente HTTP próprio sobre `httpx`, sem o SDK da Anthropic

**Decision**: a camada fala com a API da Anthropic e com o Ollama por `httpx` (assíncrono), com um leitor de SSE e um
leitor de JSON por linha escritos no projeto. O SDK `anthropic` não entra.

**Rationale**:
- O SDK 2.16.0 é Apache-2.0 (S9), mas traz oito dependências obrigatórias (S9: `anyio`, `docstring-parser`,
  `httpx2`, `jiter`, `opentelemetry-api`, `pydantic`, `sniffio`, `typing-extensions`). A licença de `httpx2` não foi
  conferida, e `opentelemetry-api` é uma biblioteca de telemetria, que o Princípio I proíbe usar para envio.
- O SDK repete pedidos sozinho: S6 diz que ele repete por padrão "the statuses 408, 409, 429, and 500 and above". O
  FR-009 proíbe nova tentativa automática. Desligar isso dependeria de configuração que precisaria ser testada a cada
  versão do SDK.
- `httpx` já está em `uv.lock` (grupo `dev`, versão 0.28.1) e as licenças da sua árvore foram conferidas (tabela
  abaixo). O protocolo é pequeno: um `POST`, eventos SSE nomeados (S5) e erros JSON com `type` e `message` (S6).

**Alternatives considered**: SDK `anthropic` (descartado pelos motivos acima); `urllib` da biblioteca padrão (sem
cliente assíncrono nem streaming com tempo-limite por leitura, o que exigiria threads); `aiohttp` (dependência nova
sem ganho sobre `httpx`, que já está no lock).

**Licenças da árvore de `httpx` (S19; versões de `uv.lock`)**:

| Pacote | Versão | Licença | Enquadramento (Princípio II) |
|--------|--------|---------|------------------------------|
| httpx | 0.28.1 | BSD-3-Clause | direta, permissiva |
| httpcore | 1.0.9 | BSD-3-Clause | transitiva, permissiva |
| h11 | 0.16.0 | MIT | transitiva, permissiva |
| anyio | 4.16.0 | MIT | transitiva, permissiva |
| idna | 3.20 | BSD-3-Clause | transitiva, permissiva |
| certifi | 2026.10.23 | MPL-2.0 | transitiva, copyleft fraco no nível de arquivo, exigida por `httpx` (permissiva), usada sem modificação: permitida e registrada aqui (Princípio II, segundo item) |
| typing_extensions | 4.16.0 | PSF-2.0 | transitiva, permissiva (sem copyleft) |

`httpx` entra no grupo `api` de `pyproject.toml` com faixa `>=0.28,<0.29`. Atualização para fora da faixa exige nova
verificação de licenças. Nada entra em `dependencies` (CLI, `serve` e `doctor` não importam a camada).

## Decision 2: Contrato da API da Anthropic usado pela camada

**Decision** (todos os valores com fonte):

| Item | Valor | Fonte |
|------|-------|-------|
| Endereço | `https://api.anthropic.com/v1/messages` (`POST`) | S4 (caminho), S5 (exemplo `curl` com o endereço completo) |
| Cabeçalhos | `x-api-key`, `anthropic-version: 2026-10-21`, `content-type: application/json` | S5 (exemplo `curl`), S3 (versão mais recente; "Anthropic recommends using the latest API version whenever possible") |
| Streaming | `"stream": true`; eventos `message_start`, `content_block_start`, `content_block_delta`, `content_block_stop`, `message_delta`, `message_stop`, `ping`, `error` | S5 |
| Deltas | `text_delta` (`text`), `input_json_delta` (`partial_json`) | S5 |
| Uso no streaming | `message_start` traz `usage` com `input_tokens`; `message_delta` traz `usage` cumulativo ("The token counts shown in the `usage` field of the `message_delta` event are *cumulative*.") | S5 |
| `stop_reason` | `end_turn`, `max_tokens`, `stop_sequence`, `tool_use`, `pause_turn`, `refusal`, `model_context_window_exceeded` | S7 (tabela de referência) |
| Erros | JSON com objeto `error` que "always includes a `type` and `message` value"; 400 `invalid_request_error`, 401 `authentication_error`, 402 `billing_error`, 403 `permission_error`, 404 `not_found_error`, 409 `conflict_error`, 413 `request_too_large`, 429 `rate_limit_error`, 500 `api_error`, 504 `timeout_error`, 529 `overloaded_error`; no streaming, `event: error` | S6, S5 |
| Parâmetros removidos | "The `temperature`, `top_p`, and `top_k` request parameters are removed." (versão `2026-10-21`) | S3 |

Consequências de design:
- Os parâmetros de geração da interface única são só `max_tokens` (obrigatório no pedido montado pela camada; S4
  descreve `max_tokens: number` sem a marca "optional") e a mensagem de sistema. A camada não aceita `temperature`,
  `top_p` nem `top_k`: a versão em uso os recusa com 400 (S3).
- `max_tokens` padrão da camada: 4 096, configurável até o máximo de saída do modelo (128K para o Haiku 5.5, S2). É uma
  escolha de design (resposta de chat com trechos citados), não um dado externo.
- `retry-after`: quando a resposta 429 traz o cabeçalho, o erro "limite atingido" leva o valor; sem o cabeçalho, o
  campo fica ausente. S6 confirma que existe 429 sem `retry-after` ("A tier spend-cap 429 has no `retry-after`
  header").
- "Contexto excedido": relido em 2026-12-02 (tarefa 1.4.1). S6 (lido por inteiro) não descreve nenhum código HTTP ou
  `type` para prompt maior que a janela do modelo; a única entrada genérica é "The API might also use this error type
  for other 4XX status codes not listed in this section." (400). O 413 `request_too_large` trata só de bytes:
  "Request exceeds the maximum allowed number of bytes" (limites S6: Messages API 128 MB). O sinal oficial existe apenas
  como `stop_reason` na resposta: S4 lista `"model_context_window_exceeded"`: "we exceeded the model's context
  window" ("In non-streaming mode this value is always non-null."). A camada mapeia esse `stop_reason` para o motivo de
  término `context_exceeded`, com o texto parcial entregue. Um 400 sem sinal de "prompt grande demais" vira
  `provider_error`, com a mensagem do provedor mascarada. Não há erro HTTP `context_exceeded` antes do fluxo: a spec
  (edge case "histórico excede o modelo") fala em erro tipificado `context_exceeded`, que aqui é entregue como término
  do fluxo (`finish_reason=context_exceeded`) quando a API sinaliza; o recorte do histórico continua da `chat-engine`.
- `refusal` e `pause_turn` são motivos de término (S7), não erros: chegam ao consumidor como `finish_reason`.
- Nenhum cabeçalho beta é enviado. A camada não usa ferramentas de servidor, lotes, cache explícito nem os parâmetros
  `service_tier`, `speed` e `inference_geo` do pedido (S4 os lista como opcionais).

## Decision 3: Modelo remoto padrão

**Decision**: `claude-haiku-5-5` como padrão; `claude-haiku-4-5` também consta da tabela de preços, para quem trocar o
modelo por configuração (FR-013).

**Rationale** (S2): o Haiku 5.5 está na tabela "Latest models", com "Claude API ID" e "Claude API alias" iguais a
`claude-haiku-5-5`, "Context window | 1M tokens", "Max output | 128K tokens" e "Retirement | Not sooner than October 7,
2027". O Haiku 4.5 aparece com 200K de contexto e 64K de saída, ids `claude-haiku-4-5` e `claude-haiku-4-5-20251001`
(S4). S2 informa que "Every Claude model ID is a pinned snapshot, including the dateless IDs used from the 4.6
generation on."

**Alternatives considered**: Haiku 4.5 como padrão (mais caro por token segundo S1 e de geração anterior). Haiku 3.5 e
Haiku 3 não aparecem em S1 nem em S2: não entram.

## Decision 4: Tabela de preços e cálculo do custo

**Decision**: a tabela de preços é o arquivo versionado `src/artigo2md/llm/pricing.json`, carregado e validado na
partida. Cada entrada tem modelo, faixas por tamanho de prompt, preço em USD por milhão de tokens por categoria,
`source_url` e `recorded_on`. Entrada sem fonte ou sem data é recusada (FR-016). O custo usa `decimal.Decimal` e é
serializado como texto decimal, nunca `float`.

**Valores registrados (S1, "Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes |
Output tokens", USD por MTok)**:

| Modelo | Faixa do prompt | Entrada | Escrita de cache 5 min | Escrita de cache 1 h | Leitura de cache | Saída |
|--------|-----------------|---------|------------------------|----------------------|------------------|-------|
| `claude-haiku-5-5` | até 100.000 tokens | 0.10 | 0.125 | 0.20 | 0.01 | 0.50 |
| `claude-haiku-5-5` | acima de 100.000 tokens | 0.50 | 0.625 | 1 | 0.05 | 2.50 |
| `claude-haiku-4-5` | única | 1 | 1.25 | 2 | 0.10 | 5 |

Regras com fonte:
- Faixa do Haiku 5.5: "Claude Haiku 5.5 is priced by prompt length: a request whose prompt is over 100,000 tokens pays
  higher prices." e "A request's prompt length counts all of its input tokens, including cache reads and cache
  writes." (S1). A soma é `cache_read_input_tokens + cache_creation_input_tokens + input_tokens` (S8: "To calculate
  total input tokens"). Acima de 100.000 (estritamente maior), todas as categorias, inclusive a saída, usam a linha
  "for prompts over 100,000 tokens" (S1, tabela).
- Custo = soma, por categoria, de `tokens × preço / 1.000.000`.

Regras de segurança (lacunas sem fonte literal):
- A divisão das escritas de cache em 5 min e 1 h vem do objeto `usage.cache_creation`
  (`ephemeral_5m_input_tokens`, `ephemeral_1h_input_tokens`): confirmado em S4 em 2026-12-02 (tarefa 1.1.1). Literal:
  "Breakdown of cached tokens by TTL"; "The number of input tokens used to create the 5 minute cache entry." e "The
  number of input tokens used to create the 1 hour cache entry." (ambos `default: 0`, `minimum: 0`). Se
  `cache_creation_input_tokens > 0` e a divisão não vier na resposta, o custo é "desconhecido". A camada não pede cache
  explícito, então o caso esperado é zero escrita. Preços por TTL em S1 (2026-12-02): "5-minute cache write | 1.25x base
  input price" e "1-hour cache write | 2x base input price" (coerentes com a tabela acima).
- `usage.service_tier`, `usage.speed` e `usage.inference_geo` existem na resposta: confirmado em S4 em 2026-12-02
  (tarefas 1.1.1 e 1.1.2). Literais: `service_tier: "standard" or "priority" or "batch" or null` ("If the request used
  the priority, standard, or batch tier."); `speed: "standard" or "fast" or null` ("The inference speed mode used for
  this request."); `inference_geo: string or null` ("The geographic region where inference was performed for this
  request."), sem lista de valores na página (o exemplo de resposta mostra `"inference_geo": "global"`). S1 (leitura de
  2026-12-02, tarefa 1.1.3): batch tem "50 percent discount on both input and output tokens"; "Fast mode provides up
  to 2.5x higher output tokens per second at premium pricing" (modelos listados: Claude Fable 5.2, Claude Mythos 5.2,
  Claude Opus 5.5 e Claude Opus 5; Haiku não consta); "For Claude 4.6 and later models, specifying US-only inference
  through the `inference_geo` parameter incurs a 1.1x multiplier on all token pricing categories" e "Global routing
  (the default) uses standard pricing". S1 não cita `priority` como camada de preço. Regra adotada (mais restritiva que
  o necessário): o custo só é calculado quando `service_tier` é `standard` ou ausente/nulo, `speed` é `standard` ou
  ausente/nulo e `inference_geo` é ausente, nulo ou `global` (o valor `global` aparece em S4 só como exemplo e S1 diz
  que o roteamento global é o padrão com preço padrão; a correspondência entre os dois é a única inferência desta
  regra e o valor é isolado em uma constante para ajuste). Qualquer outro valor (`priority`, `batch`, `fast`, região
  específica) resulta em custo "desconhecido". Assim, nenhum custo errado é mostrado como certo.
- Conferência em campo (tarefa 7.2.1, 2026-12-08): `ARTIGO2MD_ANTHROPIC=1 uv run pytest -s
  tests/test_llm_anthropic_real.py` com a chave do operador, modelo `claude-haiku-5-5`, `3 passed in 3.19s`. Os valores
  abaixo são o `TokenUsage` montado pelo adaptador (o JSON bruto da API não foi capturado). Nos quatro pedidos, `usage`
  veio `complete`, com `service_tier: "standard"`, `speed: "standard"`, `inference_geo: "global"`,
  `cache_read_input_tokens: 0`, `cache_creation_input_tokens: 0` e a divisão `cache_creation` presente com 5 min = 0 e
  1 h = 0. O adaptador só preenche a divisão quando o objeto vem na resposta. Tokens (entrada/saída): 20/4 no pedido simples sem
  streaming (`end_turn`); 27/15 no streaming (`end_turn`, 3 pedaços de texto); 442/57 na chamada de ferramenta
  (`tool_use`, argumentos `{"file_name": "relatorio.pdf"}`); 505/24 na resposta com o resultado da ferramenta
  (`end_turn`). O custo saiu `computed` nos quatro, na faixa `prompt_up_to_100000` (US$ 0,10 e 0,50 por milhão), por
  exemplo US$ 0,000004 no pedido simples (20 × 0,10 / 10⁶ + 4 × 0,50 / 10⁶). Assim, o valor `global` em
  `inference_geo`, antes visto só no exemplo de S4, foi observado em campo, e a regra de custo o trata como preço padrão.
- Modelo fora da tabela: "desconhecido" (FR-017). Sem `message_delta` final (cancelamento ou queda): "indisponível",
  com uso "parcial" (só os números já recebidos em `message_start` e no último `message_delta`) ou "ausente" (FR-017).
- Modo local: zero marcado `local` (FR-018).

**Alternatives considered**: tabela em Postgres (exigiria migração a cada mudança de preço e perderia a revisão por
diff no repositório); preço fixo no código (sem fonte e data por entrada, contra o FR-016).

## Decision 5: Chave no Keychain pelo app, com o crate `security-framework`

**Decision**: o núcleo Rust do app usa `security-framework` 3.7.0 (S17), módulo `passwords` (S18):
`set_generic_password(service: &str, account: &str, password: &[u8]) -> Result<()>`,
`generic_password(options: PasswordOptions) -> Result<Vec<u8>>` e
`delete_generic_password(service: &str, account: &str) -> Result<()>`. Serviço `artigo2md` e conta `anthropic-api-key`
(nomes do projeto, escolhidos aqui). Erro do Keychain = "não foi possível guardar a chave com segurança", sem
alternativa em texto claro (FR-003).

**Licenças (S17)**: `security-framework` 3.7.0 "MIT OR Apache-2.0"; dependências normais e não opcionais:
`bitflags` (`^2.11`), `core-foundation` (`^0.10`), `core-foundation-sys` (`^0.8.6`), `libc` (`^0.2.139`) e
`security-framework-sys` (`^2.17`), todas "MIT OR Apache-2.0" na versão mais nova lida. `libc` 0.2.191 já está fixado em
`desktop/src-tauri/Cargo.toml`. A versão exata de cada transitiva resolvida no `Cargo.lock` é conferida na tarefa que
adiciona o crate (licença lida do `Cargo.lock`/crates.io da versão resolvida).

**Árvore resolvida no `Cargo.lock` (tarefa 5.1.1, licença lida no `Cargo.toml` de cada crate baixado)**: `security-framework`
3.7.0, `security-framework-sys` 2.17.0, `bitflags` 2.13.2, `core-foundation` 0.10.1, `core-foundation-sys` 0.8.7 e `libc`
0.2.191, todas "MIT OR Apache-2.0". Nenhuma divergência da árvore registrada acima.

**Alternatives considered**: crate `keyring` (camada extra sobre o mesmo framework, licença não conferida); comando
`/usr/bin/security` (a chave iria como argumento de linha de comando, visível na lista de processos, contra o FR-028);
arquivo cifrado próprio (gestão de chave de cifra fora do escopo; o operador escolheu o Keychain em dec-014).

## Decision 6: Entrega da chave do app à API (FR-028)

**Decision**: rota `PUT /v1/assistant/credential` (corpo JSON com a chave) e `DELETE /v1/assistant/credential`, ambas
exigindo o token do app no cabeçalho `Authorization: Bearer <token>`. O token é gerado pelo app (32 bytes aleatórios
em hexadecimal, `stack::secret::random_hex`), gravado em `stack/.env` (modo 0600, como as senhas já gravadas ali) na
chave `ARTIGO2MD_API_APP_TOKEN` e repassado ao container pelo `compose.yaml`. A API compara o token em tempo constante
(`hmac.compare_digest`).

"Origem em loopback" é garantida por quatro camadas, porque o endereço do par visto dentro do container depende do
runtime e não é usado como critério:
1. a porta da API só é publicada em `127.0.0.1` (já é assim em `stack/compose.yaml`);
2. `HostGuard` só aceita `Host` `127.0.0.1` ou `localhost` (já existe em `api/security.py`);
3. as rotas de `/v1/assistant` que alteram estado recusam qualquer pedido com cabeçalho `Origin` (403), mesmo de
   origem permitida: só o núcleo Rust as chama;
4. o token do app.

A API guarda a chave só em memória (`CredentialVault`, objeto sem `__repr__` útil e sem serialização), nunca em disco,
banco, volume ou log. Limite conhecido: Python não permite zerar uma `str` com garantia; o valor sai da memória quando
o objeto é descartado.

Momentos da entrega: depois que `/health` da API responde `ok` (subida da stack), a cada guardar, substituir ou
remover e sempre que a disponibilidade informar `credential_not_delivered` com chave presente no Keychain (reinício da
API com o app aberto).

**Concorrência** (nota de infraestrutura da spec): cada geração lê uma cópia imutável da chave no início
(`CredentialVault.snapshot()`) e termina com ela. Troca ou remoção durante a geração afeta só as gerações seguintes.

**Alternatives considered**: variável de ambiente ou arquivo montado (proibidos pelo FR-028); socket Unix montado no
container (dependeria de suporte de cada runtime a sockets compartilhados, sem fonte); sem token (qualquer processo
local poderia trocar a chave e redirecionar as conversas para outra conta).

## Decision 7: Alcance do Ollama a partir do container (FR-022, FR-029)

**Decision**: a API chama o Ollama em `http://host.docker.internal:<porta>`, com a porta padrão `11434` ou a que o usuário
configura (dec-047, abaixo; só a porta, o host é fixo). A porta e o endereço de escuta padrão vêm de
S11: "Ollama binds 127.0.0.1 port 11434 by default." O nome do host vem da documentação dos runtimes:

| Runtime | Endereço documentado para o container alcançar o Mac | Alcança serviço que escuta só em `127.0.0.1`? |
|---------|-------------------------------------------------------|-----------------------------------------------|
| Docker Desktop | `host.docker.internal`: "Resolves to the internal IP address of your host"; "Docker Desktop automatically resolves this hostname" (S14) | Sem fonte: a documentação não diz |
| OrbStack | "You can use the `host.docker.internal` domain to connect to a server running on Mac." (S15) | Documentado só para rede `host` (S15: "any servers running on Mac will be accessible from the container on `localhost`"); para a rede padrão, sem fonte |
| colima | Sem fonte: as páginas do Colima (S16) não documentam endereço do host para containers. O Lima documenta `host.lima.internal` (192.168.5.2) para a VM, "This includes services that listen only on the host's `127.0.0.1`" (S16), mas não diz que containers dentro da VM o resolvem | Sem fonte para containers |

Como nenhum runtime documenta o alcance ao `127.0.0.1` do Mac pela rede padrão do Compose, o alcance é decidido por
sonda, nunca presumido: `GET /v1/assistant/local-provider` faz, de dentro do container, `GET /api/version` e
`GET /api/tags` (S12) em `host.docker.internal:<porta configurada>`, com tempo-limite total de 4 s. O resultado `reachable` ou
`unreachable` vai para a disponibilidade. Sem alcance, o modo local fica "indisponível neste runtime", com mensagem em
português, e a camada não sugere nenhum contorno (FR-022, FR-029). A API não usa `host.lima.internal`: ele não tem
fonte para containers do colima. No colima, a sonda decide; se o nome não resolver, o modo local fica indisponível.

O `compose.yaml` não ganha `extra_hosts`: Docker Desktop e OrbStack resolvem `host.docker.internal` sozinhos (S14,
S15), e `host-gateway` só está documentado para `docker run --add-host` (S14), não lido para o Compose.

**Risco aceito pelo operador (dec-015)**: se o Ollama escuta só em `127.0.0.1` e o runtime não encaminha
`host.docker.internal` para o loopback do Mac, o modo local fica indisponível nesse runtime. A tarefa de teste opt-in
(`ARTIGO2MD_STACK=1` + `ARTIGO2MD_OLLAMA=1`) registra o resultado observado em cada runtime disponível, sem mudar o
comportamento.

**Resultado observado (tarefa 7.2.2, parcial, 2026-12-03)**: no Docker Desktop 29.9.2 (contexto `desktop-linux`, macOS,
Apple Silicon), com a stack no ar, um servidor HTTP de teste escutando **só em `127.0.0.1:11434`** no Mac respondeu ao
`GET http://host.docker.internal:11434/api/version` feito de dentro do container `api`. Ou seja, nesse runtime o
`host.docker.internal` da rede padrão do Compose alcança o loopback do Mac. O teste usou um servidor de teste, não o
Ollama real (não instalado nesta máquina), e OrbStack e colima não estavam instalados: para eles a coluna da tabela
acima continua "sem fonte".

**Resultado observado (tarefa 7.2.2, 2026-12-06)**: a sonda de produção (`GET /v1/assistant/local-provider` da API no
container) foi chamada numa stack isolada (projeto Compose `artigo2md-it-<hex>` de `tests/stack_isolation.py`, imagem
da API construída do código da `main` em `474ea32`), no Docker Desktop 4.101.0 (engine 29.10.1, `linux/arm64`,
contexto `desktop-linux`), com `ARTIGO2MD_OLLAMA_PORT` apontando para um servidor HTTP de teste que escutava **só em
`127.0.0.1`** no Mac (conferido com `lsof`) e respondia `/api/version` e `/api/tags` no formato do `FakeOllamaServer`.
Com o servidor no ar, a sonda devolveu `reachable: true` e a versão do servidor de teste; o servidor registrou os dois
pedidos (`/api/version` e `/api/tags`) com `Host: host.docker.internal:<porta>`, vindos de `127.0.0.1`. Com o servidor
desligado, a mesma sonda devolveu `reachable: false`. Confirma, na versão atual do Docker Desktop e pela própria sonda,
o resultado de 2026-12-03: nesse runtime o `host.docker.internal` da rede padrão do Compose alcança o loopback do Mac.
Limites: servidor de teste, não o Ollama real (não instalado nesta máquina); OrbStack e colima não estão instalados, e
para eles a tabela acima continua "sem fonte". Nenhum comportamento foi alterado.

**Porta configurável (dec-047, tarefa 8.4.1)**: o usuário informa só a porta do Ollama (inteiro de 1 a 65535, padrão
11434); o host é fixo (`127.0.0.1` no Mac para o app, `host.docker.internal` no container) e nenhuma camada aceita
host como entrada. Persistência pelo mecanismo que o projeto já usa para portas: a chave opcional
`ARTIGO2MD_OLLAMA_PORT` em `stack/.env` (editada pelo app em `stack/env_file.rs`, comandos
`assistant_ollama_port_get`/`assistant_ollama_port_set`), repassada pelo `compose.yaml` ao container
(`ARTIGO2MD_OLLAMA_PORT: "${ARTIGO2MD_OLLAMA_PORT:-}"`) e lida por `AssistantConfig.ollama_port` em
`api/settings.py`. Vazia ou ausente vale 11434; na API, valor inválido cai no padrão com aviso que cita só o nome da
variável; no `up.sh` e na validação do app, valor presente inválido é recusado. A API só lê o ambiente ao iniciar:
a mudança vale para a API depois de reiniciar a infraestrutura (a interface avisa); o diagnóstico do app já usa a nova
porta na hora.

**Alternatives considered**: pedir `OLLAMA_HOST=0.0.0.0` (proibido pelo FR-022 e pelo Princípio I; S11 mostra esse
caminho, que a camada nunca orienta); chamar o Ollama pelo app nativo e repassar à API (contradiz dec-015, opção C);
guardar a porta na tabela de configurações do assistente (`PUT /v1/assistant/settings`), que valeria sem reiniciar mas
criaria um segundo caminho de configuração de porta e mais superfície na API, sem precedente no projeto.

## Decision 8: Contrato do Ollama usado pela camada e pelo diagnóstico

**Decision** (S12, S11):
- `GET /api/version` (versão), `GET /api/tags` (modelos locais), `POST /api/show` (informações do modelo, com campo
  `capabilities`) e `POST /api/chat` (conversa). Streaming é o padrão de `/api/chat` ("This is a streaming
  endpoint"); `"stream": false` devolve um objeto só. O streaming é "A stream of JSON objects": a camada lê um objeto
  JSON por linha.
- Resposta final: `"done": true`, `done_reason` (valores vistos em S12: `stop`, `load`, `unload`), `prompt_eval_count`
  e `eval_count` (uso de tokens; FR-018).
- Ferramentas: `tools` no pedido (itens com `type: "function"` e `function` com `name`, `parameters` e `description`
  opcional; S12/chat). Pedidos de chamada chegam em `message.tool_calls[].function.name` e
  `.function.arguments` (objeto). O Ollama não devolve identificador de chamada nos exemplos lidos: a camada gera um
  identificador local (`local-<n>`) para manter o formato único (FR-010).
- Suporte a ferramentas por modelo: confirmado em 2026-12-02 (tarefa 1.2.1) no código-fonte oficial
  (https://github.com/ollama/ollama, branch `main`, S10/S12). `types/model/capability.go` define
  `CapabilityTools = Capability("tools")` (ao lado de `"completion"`, `"insert"`, `"vision"`, `"embedding"`,
  `"thinking"`, `"image"`, `"audio"`, `"decision"`, `"speech"`). `server/routes.go` monta a resposta de `/api/show`
  com `Capabilities: m.publicCapabilities()`, e `server/images.go` inclui `CapabilityTools` quando a configuração do
  modelo, o template de chat (`"tools"` ou `"tool_call"`) ou o parser embutido indicam suporte. Regra do adaptador:
  `capabilities` contém `"tools"` → `supported`; `/api/show` respondeu sem `"tools"` → `unsupported`; falha da leitura
  de `/api/show` (rede, formato) → `unknown`. Pedido com ferramentas para `unsupported` ou `unknown` é recusado com
  `tools_not_supported` (FR-014). Recusar é seguro; ignorar seria silencioso. Limite da evidência: lido o código do
  branch `main`; versões antigas do Ollama podem não preencher `capabilities`, caso que cai em `unknown` por a lista
  vir ausente (campo ausente ≠ lista sem `"tools"`).
- Streaming no modo local: suportado em todos os modelos (é o padrão do endpoint, S12).
- `done_reason` sem correspondência no formato único vira `finish_reason: "other"`, com o valor original em
  `provider_finish_reason`.

## Decision 9: Diagnóstico do Ollama no app e conteúdo do guia (FR-019, FR-021)

**Decision**: o núcleo Rust diagnostica em até 5 s no total (SC-006):
1. instalado: `ollama` resolvido pelo `stack::locate` (S13: o app "will verify the `ollama` CLI is present in your
   PATH") ou o pacote do app em `/Applications` (S13: arrastar "the Ollama application to the system-wide
   `Applications` folder"). O nome exato do pacote (`Ollama.app`) segue **[a confirmar]**: na observação de 2026-12-02 (tarefa 1.3.1) não havia
   instalação do Ollama (`/Applications/Ollama*` inexistente e `ollama` fora do `PATH` na máquina do agente), então
   nada foi observado. Pendência registrada como observação futura do operador; até lá, só o executável `ollama` conta;
2. em execução: `GET http://127.0.0.1:11434/api/version` responde (S11, S12);
3. modelos: `GET /api/tags`; com lista vazia, "sem modelos";
4. "não alcançável": porta fechada com Ollama instalado é "instalado e parado"; resposta que não segue o formato
   esperado (outro serviço na porta) ou falha da sonda do container (Decision 7) é "não alcançável".

**Porta (dec-047, tarefa 8.4.1)**: os passos 2 e 3 usam `http://127.0.0.1:<porta>` com a porta configurada pelo
usuário (padrão 11434; Decision 7). O diagnóstico testa só essa porta: não varre portas, não lista processos e não lê
o ambiente do `launchd`, porque nenhuma fonte (S11 a S13) descreve um sinal local confiável de que o Ollama roda em
outra porta, e uma varredura tocaria portas que não são do Ollama (block-003). Por isso o caso "Ollama em execução
fora da porta configurada" é indistinguível de "parado": o resultado é "instalado e parado" e o guia inclui o passo
"Conferir a porta do Ollama", que manda conferir a porta em Configurações. "Não alcançável" fica restrito às duas
causas do item 4 (a antiga leitura de "porta diferente da padrão" como "não alcançável" foi substituída).

Conteúdo do guia (dado versionado no app; cada passo cita a fonte; passo sem fonte é recusado por teste):

| Passo | Texto-base (com fonte) |
|-------|------------------------|
| Requisito | "MacOS Sonoma (v14) or newer"; "Apple M series (CPU and GPU support) or x86 (CPU only)" (S13, macos) |
| Instalar | baixar `https://ollama.com/download/Ollama.dmg` (S13, download/mac), montar e arrastar o aplicativo para `Applications` (S13, macos) |
| Iniciar | "Open the app" (S13, quickstart) |
| Obter um modelo | `ollama pull <modelo>`, com o exemplo oficial `ollama pull gemma4:e2b` e a nota "The model download is about 7.2 GB." (S13, quickstart) |

O guia não recomenda modelo próprio e não afirma suporte a ferramentas de nenhum modelo. Endereços e comandos aparecem
como texto copiável; o app não abre navegador nem executa nada (FR-021).

## Decision 10: Persistência de escolha de provedor e aceite do aviso

**Decision**: migração `0004_assistant.sql` no `artigo2md.store` (Postgres da stack, já em uso), com
`assistant_settings` (linha única: provedor, modelo remoto, modelo local) e `assistant_notice_acceptances` (versão do
aviso, data do aceite). Leitura com erro, linha ausente ou versão diferente da atual = "não aceito" (FR-006). As rotas
que gravam esses dados exigem o token do app (Decision 6), para que só o app, por ação do usuário, registre o aceite.

**Rationale**: o Postgres é local à instalação e é a persistência que a API já usa; a escolha precisa sobreviver a
reinícios (FR-025). Nenhum eixo estrutural novo: persistência e arquitetura já decididas no roadmap e em dec-014/015.

**Alternatives considered**: guardar no app e entregar junto com a chave (o aceite valeria só com o app aberto, mas a
`chat-engine` roda na API); arquivo no volume de dados (sem transação e sem migração versionada).

## Decision 11: Tempos-limite padrão (FR-009)

**Decision** (escolhas de design, configuráveis por variável de ambiente da API):
`ARTIGO2MD_LLM_CONNECT_TIMEOUT_S=10` (abrir a conexão) e `ARTIGO2MD_LLM_READ_TIMEOUT_S=60` (intervalo máximo entre
dois pedaços ou eventos, inclusive `ping`; S5 diz que o fluxo pode conter `ping`). Estourou: erro `timeout`. Para o
Ollama local, o mesmo par, com a conexão limitada a 2 s (loopback).

## Decision 12: Higiene de log e modo de diagnóstico (FR-012)

**Decision**: o logger `artigo2md.llm` registra só metadados (provedor, modelo, duração, motivo de término, uso,
custo, código do erro). Conteúdo de mensagens, respostas e argumentos só vai para `artigo2md.llm.debug`, ligado por
`ARTIGO2MD_LLM_DEBUG=1`, sempre depois do mascaramento da chave. Toda mensagem de erro do provedor passa pelo
mascaramento antes de sair da camada. O sufixo de identificação mostrado é de 4 caracteres (escolha de design).
