# Tarefas artigo2md - Camada única de LLM do assistente (llm-providers)

Escopo: backlog da feature `llm-providers`, derivado de `spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `contracts/llm-interface.md`, `contracts/assistant-http.md`, `contracts/desktop-assistant.md` e dos checklists `requirements.md`, `api.md`, `security.md` e `ux.md`. Cobre: fechamento dos gaps `{auto}` dos checklists e releitura das fontes marcadas **[a confirmar]** na research (FASE 1), pacote `artigo2md.llm` (tipos, erros, preços, cofre da chave, aviso, adaptadores Anthropic e Ollama, fábrica e provedor simulado), persistência e rotas `/v1/assistant` da API, configuração da stack, módulo `assistant` do app nativo (Keychain, entrega da chave, diagnóstico do Ollama, guia), tela mínima nas Configurações, testes, documentação e fechamento. Decisões humanas em vigor: block-001/dec-014 (chave no Keychain do app, entregue à API por loopback e mantida só em memória), block-002/dec-015 (diagnóstico e guia no app; a API em container chama o Ollama pelo endereço de host do runtime; sem alcance, o modo local fica indisponível, sem contorno), dec-009 (aceite do aviso único por instalação, só para a Exceção A), dec-010 (uso parcial e custo indisponível em geração interrompida), dec-011 (tela mínima de diagnóstico e guia nas Configurações).

**Legenda de status:**
- `[ ]` Pendente
- `[~]` Em andamento
- `[x]` Concluido
- `[!]` Bloqueado

**Legenda de criticidade:**
- `[C]` Critico - Impacto financeiro direto ou bloqueante
- `[A]` Alto - Funcionalidade essencial
- `[M]` Medio - Necessario mas sem urgencia imediata

**Convenções deste backlog:**
- Sintaxe (nomes de arquivos, funções, variáveis, rotas, colunas, chaves JSON) em inglês; mensagens ao usuário e documentação em português (constitution, princípio III).
- Nenhum dado factual externo (endereço, cabeçalho, campo de resposta, preço, id de modelo, licença, nome de pacote) é escrito sem fonte: cada valor vem da `research.md` com a fonte S1..S19 ou de leitura nova de fonte oficial registrada na tarefa. Sem fonte, vale o comportamento seguro descrito na research ("desconhecido", recusa, "indisponível") e a tarefa não inventa o valor (constitution, princípio V).
- Tarefas marcadas "(manual - operador)" dependem do operador (chave real da Anthropic, Ollama real, runtimes Docker reais, usuários de teste); o agente não as executa nem as marca como concluídas por relato.
- `cargo` fica em `~/.cargo/bin` (fora do `PATH`): use `PATH="$HOME/.cargo/bin:$PATH"` ou o caminho completo.
- Gate de testes do projeto: `uv run pytest`; com mudanças no app desktop, também `cargo test --locked` em `desktop/src-tauri` e `npm test` em `desktop/` (constitution, princípio IV).
- Nada de commit, push ou PR sem pedido do operador. `artigo2md.llm` nunca é importado por `convert`, `serve`, `doctor` nem `worker` (plan, Constraints).
- Tarefas de requisito (FASE 1) editam `spec.md`, `plan.md`, `research.md`, `data-model.md`, `contracts/*`, `docs/roadmap.md` e os checklists; cada edição cita a tarefa de origem.

---

## FASE 1 - Requisitos: gaps dos checklists e releitura de fontes

### 1.1 Reler S1 e S4 e fechar `usage`, `cache_creation` e `service_tier` (research D4) `[A]`

Ref: checklists/requirements.md CHK006; checklists/api.md CHK046; research D4; plan "Riscos e mitigação"; data-model TokenUsage e MessageCost

- [x] 1.1.1 Reler S1 (preços) e S4 (Messages API) e registrar na research D4, com a data da leitura, a redação literal sobre os campos `usage.cache_creation` (`ephemeral_5m_input_tokens`, `ephemeral_1h_input_tokens`), `usage.service_tier`, `usage.speed` e `usage.inference_geo`
- [x] 1.1.2 Para cada campo, trocar a marca **[a confirmar]** por "confirmado em S1/S4 em <data>" ou manter a marca com a frase "sem fonte literal; vale a regra segura" quando a leitura não encontrar o texto; nenhum valor é presumido
- [x] 1.1.3 Registrar quais valores de `service_tier`, `speed` e `inference_geo` correspondem à tabela de preços padrão; se a fonte não disser, manter a regra "só `standard` ou ausente/nulo é calculado; qualquer outro valor vira custo desconhecido" (CHK046)
- [x] 1.1.4 Propagar o resultado ao `data-model.md` (TokenUsage, MessageCost "unknown") e ao cenário 7 do `quickstart.md`, sem mudar o comportamento seguro já escrito
- [x] 1.1.5 Marcar CHK006 (parte D4) e CHK046 nos checklists citando esta tarefa

### 1.2 Confirmar o valor de capacidade de ferramentas do Ollama (research D8) `[A]`

Ref: checklists/requirements.md CHK006; research D8; data-model ModelCapabilities; spec FR-014, FR-020

- [x] 1.2.1 Localizar no código-fonte oficial do Ollama (repositório citado em S10/S12) o valor do campo `capabilities` de `/api/show` que indica suporte a ferramentas e registrar na research D8 o arquivo, o trecho literal e a data da leitura
- [x] 1.2.2 Se o valor for confirmado, atualizar o data-model (ModelCapabilities) e a regra do adaptador: modelo com o valor é `supported`, modelo sem o valor é `unsupported`, falha de leitura de `/api/show` é `unknown`
- [x] 1.2.3 Se não for possível confirmar, manter `unknown` e a recusa explícita `tools_not_supported`, escrevendo na research D8 que o valor segue sem fonte
- [x] 1.2.4 Ajustar a tabela do `contracts/assistant-http.md` (`local-provider`, campo `tools`) se a regra mudar
- [x] 1.2.5 Marcar CHK006 (parte D8) citando esta tarefa

### 1.3 Confirmar o nome do pacote do aplicativo Ollama (research D9) `[M]`

Ref: checklists/requirements.md CHK006; research D9; spec FR-019

- [x] 1.3.1 Observar, na máquina do operador ou do agente, se o pacote instalado em `/Applications` se chama `Ollama.app`, e registrar na research D9 o resultado observado e a data (sem instalar nada)
- [x] 1.3.2 Sem instalação real para observar, manter na research D9 "só o executável `ollama` conta" e registrar a pendência como observação futura do operador
- [x] 1.3.3 Ajustar o `contracts/desktop-assistant.md` e a tabela de estados do diagnóstico conforme o resultado
- [x] 1.3.4 Marcar CHK006 (parte D9) citando esta tarefa

### 1.4 Reler S6 e S4 e fechar o sinal de "contexto excedido" (research D2) `[A]`

Ref: checklists/requirements.md CHK006; research D2; spec Edge Cases (histórico excede o modelo), FR-009; contracts/llm-interface.md "Mapeamento Anthropic"

- [x] 1.4.1 Reler S6 (erros) e S4 e registrar na research D2 se existe sinal oficial de "prompt grande demais" (código HTTP e `type`) e a redação literal, com a data da leitura
- [x] 1.4.2 Se existir, acrescentar a linha ao mapeamento HTTP de `contracts/llm-interface.md` (erro `context_exceeded` antes do fluxo) e ao quickstart; se não existir, manter "400 sem sinal vira `provider_error`" e o `stop_reason` `model_context_window_exceeded` como `finish_reason=context_exceeded`
- [x] 1.4.3 Conferir que a redação do edge case da spec ("erro tipificado contexto excedido") continua verdadeira com o resultado e, se não, ajustar o texto da spec citando esta tarefa
- [x] 1.4.4 Marcar CHK006 (parte D2) citando esta tarefa

### 1.5 Esclarecer FR-023 contra o campo `missing` do data-model (CHK019) `[M]`

Ref: checklists/requirements.md CHK019; spec FR-023; data-model Availability; contracts/desktop-assistant.md `assistant_key_status`

- [x] 1.5.1 Registrar em FR-023 e no data-model (Availability) que a API usa um código único, `credential_not_delivered`, para "chave ausente" e "chave não entregue à API", porque a API só sabe se tem a chave em memória
- [x] 1.5.2 Registrar que quem distingue as duas situações é o app, que consulta o Keychain (`assistant_key_status`: `present` e `delivered`), e que a mensagem em português de `availability` cobre as duas situações
- [x] 1.5.3 Conferir que os cenários US1-3, US2-6 e US7-1 e o edge case "o app entrega a chave mas a API não está de pé" continuam coerentes com o texto novo
- [x] 1.5.4 Marcar CHK019 em `checklists/requirements.md` citando esta tarefa

### 1.6 Registrar a obrigação SEC-06 no artefato da `chat-engine` (CHK066) `[A]`

Ref: checklists/security.md CHK066; plan SEC-06; docs/roadmap.md item 13 (`chat-engine`); spec "Fica para a chat-engine"

- [x] 1.6.1 Acrescentar à descrição do item 13 do `docs/roadmap.md` a obrigação da `chat-engine`: validar os argumentos de chamada de ferramenta contra o `input_schema`, tratar os trechos recuperados como não confiáveis (injeção indireta) e limitar o número de rodadas de ferramenta
- [x] 1.6.2 Citar no texto do roadmap a origem (`llm-providers`, plan SEC-06) para que o `specify` da `chat-engine` a encontre
- [x] 1.6.3 Conferir que a edição do roadmap não altera nenhum outro item, a ordem nem as dependências
- [x] 1.6.4 Marcar CHK066 em `checklists/security.md` citando esta tarefa

### 1.7 Definir estados, atualização, acessibilidade e escolha do modelo local na tela mínima (CHK074-CHK077) `[A]`

Ref: checklists/ux.md CHK074, CHK075, CHK076, CHK077; spec FR-020, FR-021, SC-006; contracts/desktop-assistant.md "Tela mínima"; ADR da disposição estilo JetBrains (memória do projeto)

- [x] 1.7.1 Definir em `contracts/desktop-assistant.md` os estados de carregamento e de falha do diagnóstico (CHK075): indicador enquanto o diagnóstico roda (limite de 5 s), mensagem em português quando a consulta à stack falha ou estoura o tempo, e a regra de que o resultado local ainda aparece quando só a sonda do container falha
- [x] 1.7.2 Definir a reexecução (CHK076): botão "Verificar de novo" que refaz o diagnóstico, mais nova verificação quando a janela voltar ao foco; sem atualização por intervalo, para não gerar tráfego contínuo
- [x] 1.7.3 Definir os requisitos de acessibilidade (CHK074): navegação por teclado em todos os controles, ordem de foco previsível, rótulos para leitor de tela, estado anunciado por região `aria-live`, campos copiáveis somente-leitura com rótulo e botão "Copiar", contraste conforme os tokens existentes do app
- [x] 1.7.4 Resolver a ambiguidade FR-020 vs FR-021 (CHK077): a escolha do modelo local é feita na tela mínima por um seletor da lista diagnosticada que grava `local_model` por `PUT /v1/assistant/settings`; a escolha do provedor (Claude Haiku ou Ollama) fica na `desktop-chat`
- [x] 1.7.5 Refletir 1.7.4 em FR-021, na lista de comandos do contrato (comandos `assistant_settings_get` e `assistant_local_model_set`) e na cobertura de requisitos do plan
- [x] 1.7.6 Marcar CHK074-CHK077 em `checklists/ux.md` citando esta tarefa

### 1.8 Registrar os itens `{humano}` abertos dos checklists `[M]`

Ref: checklists/requirements.md CHK012, CHK027, CHK028; checklists/api.md CHK034; checklists/security.md CHK067; checklists/ux.md CHK078

- [x] 1.8.1 Conferir que CHK012, CHK027, CHK028, CHK034, CHK067 e CHK078 permanecem `[ ]` nos checklists, sem resposta presumida, e que cada um cita o dono (o operador)
- [x] 1.8.2 Confirmar na seção "Escopo Excluido" deste backlog que nenhum desses itens virou tarefa executável e que o comportamento padrão enquanto estiverem abertos está escrito (CHK034: HTTP 402, 403 e 529 caem em `provider_error` com mensagem mascarada)
- [x] 1.8.3 Listar os seis itens, com o impacto, no relatório da onda de fechamento (tarefa 7.6) para decisão do operador

---

## FASE 2 - Fundação Python: dependência, tipos, preços, cofre e aviso

### 2.1 Acrescentar `httpx` ao grupo `api` e conferir licenças `[A]`

Ref: plan Technical Context; research D1 e S19; spec FR-027; stack/api/Dockerfile (`uv sync --frozen --only-group api`)

- [x] 2.1.1 Acrescentar `httpx>=0.28,<0.29` ao grupo `api` de `pyproject.toml` e atualizar `uv.lock` (`uv lock`), sem tocar em `dependencies`
- [x] 2.1.2 Reconferir a licença de `httpx` e das dependências transitivas obrigatórias nos `METADATA` do ambiente (S19) e comparar com a árvore registrada na research D1, incluindo `certifi` (MPL-2.0, transitiva sem modificação)
- [x] 2.1.3 Conferir que a imagem da API instala o grupo `api` com o `httpx` (`uv sync --frozen --only-group api` não falha por lock desatualizado)
- [x] 2.1.4 Escrever teste que importa `artigo2md.cli` e afirma que `artigo2md.llm` e `httpx` não estão em `sys.modules` (insumo de FR-024 e SC-009; arquivo `tests/test_llm_isolation.py`)

### 2.2 Tipos e erros tipificados do pacote `artigo2md.llm` `[A]`

Ref: data-model (GenerationRequest, ResponseEvent, TokenUsage, MessageCost, LLMError); spec FR-001, FR-009, FR-010, FR-011, FR-017; contracts/llm-interface.md

- [x] 2.2.1 Criar `src/artigo2md/llm/__init__.py` sem importar `httpx` nem o resto no nível do módulo (importação preguiçosa)
- [x] 2.2.2 Criar `src/artigo2md/llm/types.py` com dataclasses imutáveis: `ProviderId`, `ModelCapabilities`, `Message`, `TextPart`, `ToolCallPart`, `ToolResultPart`, `ToolDefinition`, `GenerationRequest`, `TextDelta`, `ToolCall`, `Final`, `GenerationResult`, `TokenUsage`, `CostLine`, `MessageCost`
- [x] 2.2.3 Validar nos construtores: papéis `user`/`assistant`, ao menos uma mensagem, nome de ferramenta `^[a-zA-Z0-9_-]{1,64}$`, `input_schema` objeto, campo extra recusado, partes não textuais recusadas com `non_text_content`
- [x] 2.2.4 Criar `src/artigo2md/llm/errors.py` com `LLMError` e os 14 códigos do data-model (`key_rejected`, `notice_not_accepted`, `key_missing`, `no_connection`, `rate_limited`, `context_exceeded`, `interrupted`, `local_unavailable`, `tools_not_supported`, `invalid_tool_call`, `timeout`, `provider_error`, `non_text_content`, `request_too_large`) e mensagens em português; `retry_after_s` opcional em `rate_limited`
- [x] 2.2.5 Garantir que `invalid_tool_call` guarda o texto bruto só em atributo de diagnóstico, fora de `str()`, `repr()` e do log padrão (FR-012)
- [x] 2.2.6 Escrever `tests/test_llm_types.py`: construção válida e inválida de cada tipo, imutabilidade, rejeição de conteúdo não textual, mensagens em português e ausência de campo `temperature`/`top_p`/`top_k`

### 2.3 Cofre da chave em memória e mascaramento `[C]`

Ref: spec FR-003, FR-004, FR-012, FR-028; research D6, D12; data-model CredentialVault; plan SEC-05

- [x] 2.3.1 Criar `src/artigo2md/llm/credentials.py` com `CredentialVault`: `deliver(key)`, `clear()`, `status()` (`present`, `suffix` de 4 caracteres, `delivered_at`) e `snapshot()`
- [x] 2.3.2 Normalizar a chave na entrega (remover espaços e quebras de linha das pontas) e recusar vazia, acima de 512 bytes ou com caractere de controle (`credential_invalid`)
- [x] 2.3.3 Impedir `repr`, `str`, `pickle` e serialização do cofre de expor a chave; `snapshot()` devolve a chave só para a chamada em curso
- [x] 2.3.4 Implementar o mascaramento da chave em texto arbitrário (mensagens de erro do provedor, logs, diagnóstico), incluindo a chave inteira e trechos grandes dela
- [x] 2.3.5 Escrever `tests/test_llm_credentials.py`: entrega, substituição, remoção idempotente, normalização, recusas, `repr` sem chave, mascaramento de erro que ecoa a chave, e snapshot imutável quando a chave troca ou é removida durante uma geração (research D6)

### 2.4 Tabela de preços e cálculo do custo `[A]`

Ref: spec FR-015, FR-016, FR-017, FR-018, SC-004; research D4; data-model PriceEntry e MessageCost; checklists/api.md CHK043-CHK046. Depende de 1.1

- [x] 2.4.1 Criar `src/artigo2md/llm/pricing.json` (`schema_version: 1`) com as entradas `claude-haiku-5-5` (duas faixas) e `claude-haiku-4-5` exatamente como registradas na research D4 (S1), cada uma com `source_url`, `recorded_on` e preços em texto decimal por MTok
- [x] 2.4.2 Criar `src/artigo2md/llm/pricing.py`: carga e validação na partida (entrada sem `source_url` https, sem data, faixas não contíguas ou preço inválido faz a carga falhar e todo custo virar `unknown`, sem derrubar a API)
- [x] 2.4.3 Calcular o custo com `decimal.Decimal`, por categoria (`input`, `cache_write_5m`, `cache_write_1h`, `cache_read`, `output`), serializando texto decimal; faixa pelo prompt total `input + cache_read + cache_creation` (estritamente acima de 100.000 muda a faixa para todas as categorias)
- [x] 2.4.4 Aplicar as regras seguras: modelo fora da tabela é `unknown`; escrita de cache sem divisão é `unknown`; `service_tier`/`speed`/`inference_geo` fora da regra confirmada em 1.1 é `unknown`; uso `partial` ou `absent` é `unavailable`; Ollama é `local_zero`
- [x] 2.4.5 Escrever `tests/test_llm_pricing.py` com massa independente (recálculo manual): Haiku 5.5 com 100.000 e 100.001 tokens contando cache, Haiku 4.5, modelo fora da tabela, uso parcial e ausente, nível de serviço diferente do padrão, modo local, entrada sem fonte e arquivo corrompido; nenhum caso devolve zero ou estimativa onde o correto é `unknown` ou `unavailable` (SC-004)

### 2.5 Aviso da Exceção A: versão, conteúdo mínimo e portão `[C]`

Ref: spec FR-005, FR-006, SC-001; data-model NoticeAcceptance; constitution princípio I, Exceção A; checklists CHK023, CHK028, CHK065

- [x] 2.5.1 Criar `src/artigo2md/llm/notice.py` com `NOTICE_VERSION` (inteiro) e o conteúdo mínimo: o que sai da máquina (pergunta, histórico da conversa, trechos recuperados) e o que não sai (arquivo original, Markdown completo), em português
- [x] 2.5.2 Definir o leitor de aceite como interface injetável (`NoticeReader`) que devolve aceito somente quando existe aceite da versão atual; qualquer erro de leitura, registro ausente ou ilegível é "não aceito" (fail-closed)
- [x] 2.5.3 Registrar no módulo que o texto final do aviso é aprovado na `desktop-chat` e que mudar a versão exige novo aceite
- [x] 2.5.4 Escrever teste do leitor: aceito, versão antiga, ausente, erro de leitura e registro corrompido (todos "não aceito" exceto o primeiro)

---

## FASE 3 - Provedores, fábrica e suíte de contrato

### 3.1 Provedor simulado e servidores falsos (`tests/fake_llm.py`) `[A]`

Ref: spec FR-026, SC-005, SC-008; contracts/llm-interface.md "Provedor simulado"; research D2, D8

- [x] 3.1.1 Criar `tests/fake_llm.py` com `FakeAnthropicServer`, um `httpx.MockTransport` que reproduz o SSE da research D2 (`message_start`, `content_block_*`, `message_delta`, `message_stop`, `ping`, `error`) com pausas configuráveis, erros HTTP e queda no meio
- [x] 3.1.2 Acrescentar `FakeOllamaServer` que reproduz `/api/version`, `/api/tags`, `/api/show` e `/api/chat` (JSON por linha, `done`, `tool_calls`) com os campos da research D8, sem inventar campo fora dela
- [x] 3.1.3 Registrar, em cada servidor falso, a lista de requisições recebidas (host, caminho, cabeçalhos sem a chave literal em log) para os testes de destino e de cabeçalho
- [x] 3.1.4 Criar o `FakeProvider` do contrato da interface (respostas roteirizadas) para a `chat-engine` testar sem rede
- [x] 3.1.5 Escrever `tests/test_fake_llm.py` que prova que os servidores falsos emitem as sequências esperadas e que o primeiro pedaço é entregue antes do último ser emitido (pausas configuráveis)

### 3.2 Adaptador da Anthropic (`anthropic.py`) `[C]`

Ref: spec FR-001, FR-002, FR-007..FR-012, FR-013, FR-015; research D2, D3, D11, D12; contracts/llm-interface.md "Mapeamento Anthropic"; plan SEC-02, SEC-03, SEC-05. Depende de 1.4, 2.2, 2.3, 2.4, 2.5, 3.1

- [x] 3.2.1 Implementar o leitor SSE com teto de 1 MiB por linha e 16 MiB por resposta (acima: `provider_error`) e relógio de leitura que zera em `ping`
- [x] 3.2.2 Montar o pedido para `https://api.anthropic.com/v1/messages` com `x-api-key`, `anthropic-version: 2026-10-21`, `content-type: application/json`, `stream` conforme o modo, `max_tokens` obrigatório e sem `temperature`, `top_p`, `top_k`, cabeçalho beta, `service_tier`, `speed` nem `inference_geo`
- [x] 3.2.3 Criar o cliente com `httpx.AsyncClient(trust_env=False, follow_redirects=False)`, verificação TLS padrão e tempos-limite de conexão (10 s) e de leitura (60 s) configuráveis
- [x] 3.2.4 Mapear os eventos SSE conforme o contrato: `text_delta` em `TextDelta`; `input_json_delta` acumulado e convertido em `ToolCall` só ao fechar o bloco com objeto JSON válido; falha ou não-objeto em `invalid_tool_call`; `message_delta` cumulativo para uso; `message_stop` em `Final` com uso `complete` e custo calculado
- [x] 3.2.5 Mapear erros: 401 em `key_rejected`; 429 em `rate_limited` com `retry-after` quando houver; demais HTTP em `provider_error` com mensagem mascarada; falha de rede em `no_connection`; estouro de tempo em `timeout`; `event: error` e fim sem `message_stop` em `Final(error=...)`; sinal de contexto excedido conforme o resultado de 1.4
- [x] 3.2.6 Implementar `stream`/`generate` com um único `Final` por geração, cancelamento idempotente que fecha a resposta e devolve `Final(cancelled)` com uso `partial` ou `absent` e custo `unavailable`, e estado independente por geração (snapshot da chave)
- [x] 3.2.7 Ordenar os portões antes de abrir conexão: validação do pedido (conteúdo textual, teto de texto `ARTIGO2MD_LLM_MAX_REQUEST_CHARS` com padrão 200 000, `max_tokens` até o teto), depois aviso, depois chave
- [x] 3.2.8 Escrever `tests/test_llm_anthropic.py`: cenários 1, 2, 3, 5 e 6 do quickstart (pedido simples com cabeçalhos e corpo capturados, recusas sem conexão, 401 com a chave no corpo mascarada, streaming, cancelamento, queda, ferramenta em três partes, JSON quebrado)

### 3.3 Adaptador do Ollama e sonda (`ollama.py`) `[A]`

Ref: spec FR-014, FR-018, FR-019, FR-020, FR-022, FR-029; research D7, D8; contracts/llm-interface.md "Mapeamento Ollama"; plan SEC-03. Depende de 1.2, 2.2, 3.1

- [x] 3.3.1 Implementar o leitor de JSON por linha com os mesmos tetos (1 MiB por linha, 16 MiB por resposta; acima: `local_unavailable`)
- [x] 3.3.2 Montar `POST /api/chat` para `http://host.docker.internal:11434` (único destino do modo local), com `tools` quando houver, e cliente com `trust_env=False` e `follow_redirects=False`; conexão limitada a 2 s
- [x] 3.3.3 Mapear a resposta: `message.content` em `TextDelta`; `message.tool_calls[]` em `ToolCall` com `call_id="local-<n>"` e argumentos objeto (senão `invalid_tool_call`); `done: true` em `Final` com uso de `prompt_eval_count` e `eval_count` e custo `local_zero`; `done_reason` sem correspondência em `finish_reason="other"` com o original em `provider_finish_reason`
- [x] 3.3.4 Implementar `capabilities(model)` conforme 1.2 (`/api/show`), recusando antes de conectar com `tools_not_supported` quando a lista de ferramentas vier para modelo `unsupported` ou `unknown`
- [x] 3.3.5 Mapear conexão recusada, caída ou cortada no meio em `local_unavailable` com instrução em português para iniciar o Ollama, sem iniciá-lo
- [x] 3.3.6 Implementar a sonda do container (`GET /api/version` e `GET /api/tags`, tempo-limite total de 4 s) com conferência do formato de `/api/version`; outro serviço na porta ou nome que não resolve vira `reachable: false`
- [x] 3.3.7 Escrever `tests/test_llm_ollama.py`: pedido, streaming, ferramentas, `tools_not_supported`, queda no meio, custo `local_zero`, destino único, sonda com os cinco resultados simulados e tempo máximo

### 3.4 Fábrica `build_provider` e portões compartilhados `[A]`

Ref: contracts/llm-interface.md "Fábrica" e regras comuns; spec FR-005, FR-011, FR-025; plan SEC-02, SEC-04, SEC-08

- [x] 3.4.1 Criar `src/artigo2md/llm/provider.py` com `LLMProvider`, `Generation`, `LLMDeps` e `build_provider(settings, deps)` que só cria cliente para os destinos fixos (sem endereço configurável)
- [x] 3.4.2 Validar `remote_model` e `local_model` com `^[A-Za-z0-9._:-]{1,128}$` (SEC-08) e impedir que entrem em URL
- [x] 3.4.3 Aplicar a validação do pedido antes de qualquer conexão (texto, ferramentas com suporte, tetos) e recusar com `request_too_large` o texto total acima do teto e `max_tokens` acima do teto
- [x] 3.4.4 Garantir que a camada nunca repete pedido nem troca de provedor (FR-009, FR-025), com teste que conta as tentativas do servidor falso
- [x] 3.4.5 Registrar no logger `artigo2md.llm` só metadados (provedor, modelo, duração, motivo de término, uso, custo, código de erro) e o conteúdo apenas em `artigo2md.llm.debug` quando `ARTIGO2MD_LLM_DEBUG=1`, sempre mascarado (SEC-05, SEC-07)

### 3.5 Suíte de contrato única e guarda de rede `[A]`

Ref: spec SC-001, SC-003, SC-005, SC-008; quickstart cenários 2, 5, 6, 9; plan SEC-02

- [x] 3.5.1 (`tests/test_network_guard.py` já existia com o guarda de loopback do conftest; o guarda por host da camada ficou em `tests/network_guard.py` + `tests/test_llm_network_guard.py`) Criar um guarda que falha o teste se qualquer conexão real ou host fora da lista fixa for aberto
- [x] 3.5.2 Criar `tests/test_llm_contract.py`, escrita só contra a interface única, parametrizada para o provedor Anthropic simulado e o Ollama simulado: resposta simples, streaming (equivalência de texto e uso com `generate`), cancelamento, uso de ferramentas, um único `Final` por geração (SC-005)
- [x] 3.5.3 Cobrir no contrato as gerações simultâneas (fluxo, cancelamento e custo independentes) e a ordem dos portões (aviso antes de chave)
- [x] 3.5.4 Provar com o guarda de rede que os pedidos sem aviso, sem chave e com aviso de versão antiga não abrem nenhuma conexão (SC-001)
- [x] 3.5.5 Provar que o único destino do modo remoto é `api.anthropic.com` e o do modo local é `host.docker.internal:11434`, e que proxy do ambiente e redirecionamento são ignorados (SEC-02)

---

## FASE 4 - Persistência, rotas `/v1/assistant` e configuração da stack

### 4.1 Migração `0004_assistant.sql`, repositório e paridade do banco falso `[A]`

Ref: spec FR-006, FR-025; research D10; data-model AssistantSettings e NoticeAcceptance; src/artigo2md/store; tests/test_fake_store_parity.py

- [x] 4.1.1 Criar `src/artigo2md/store/migrations/0004_assistant.sql` com `assistant_settings` (linha única `CHECK (id = 1)`, `provider` com `CHECK` em `anthropic`/`ollama`, `remote_model` não vazio, `local_model` nulo, `updated_at`) e `assistant_notice_acceptances` (`notice_version > 0`, `accepted_at`)
- [x] 4.1.2 Acrescentar a `models.py` e `repository.py` leitura e gravação de configurações (padrão: `anthropic` e `claude-haiku-5-5` sem linha) e de aceite, no padrão `_row_to_*` existente
- [x] 4.1.3 Garantir que erro de leitura do aceite vira "não aceito" e que a escolha de provedor nunca muda sozinha
- [x] 4.1.4 Replicar os métodos novos em `tests/fake_store.py` e estender `tests/test_fake_store_parity.py`
- [x] 4.1.5 Escrever testes unitários do repositório e do migrador (`tests/test_store_repository_unit.py`, `tests/test_store_migrations.py`) para a migração 0004, e o teste de integração opt-in com Postgres real quando `ARTIGO2MD_STACK=1`

### 4.2 Configuração da API, token do app e códigos de erro `[A]`

Ref: contracts/assistant-http.md "Autorização"; plan "Source Code"; spec FR-024, FR-028; src/artigo2md/api/settings.py, errors.py, security.py

- [x] 4.2.1 Acrescentar a `api/settings.py` `ARTIGO2MD_API_APP_TOKEN`, `ARTIGO2MD_LLM_CONNECT_TIMEOUT_S` (10), `ARTIGO2MD_LLM_READ_TIMEOUT_S` (60), `ARTIGO2MD_LLM_MAX_REQUEST_CHARS` (200 000), o teto de `max_tokens` (padrão de design 4 096, teto 16 384) e `ARTIGO2MD_LLM_DEBUG`, sem expor o valor do token em `repr` nem em log
- [x] 4.2.2 Acrescentar a `api/errors.py` os códigos `app_token_invalid` (401), `assistant_not_configured` (503) e `credential_invalid` (422), com mensagens em português
- [x] 4.2.3 Implementar a dependência de autorização: token por `Authorization: Bearer` comparado em tempo constante, recusa de `Origin` com 403 `origin_not_allowed` nas rotas de escrita, e 503 em todas as rotas do assistente quando o token não está configurado, sem afetar o resto da API
- [x] 4.2.4 Garantir que `CORS_REQUEST_HEADERS` não ganha `Authorization` e que o token nunca aparece em resposta nem em log
- [x] 4.2.5 Estender `tests/test_api_settings.py` e `tests/test_api_errors.py` com os campos e códigos novos, incluindo token vazio e comparação em tempo constante

### 4.3 Disponibilidade do assistente `[A]`

Ref: spec FR-023, FR-024, FR-025, US7; data-model Availability; contracts/assistant-http.md `GET /availability`. Depende de 1.5

- [x] 4.3.1 Criar `src/artigo2md/llm/availability.py` que calcula `provider`, `state`, `missing` e `message` em português a partir do cofre, do aceite, das configurações e da sonda
- [x] 4.3.2 Implementar os códigos `credential_not_delivered`, `notice_not_accepted`, `local_provider_not_ready`, `local_provider_unreachable_from_runtime` e `settings_unreadable`, com a regra de 1.5 para chave ausente e não entregue
- [x] 4.3.3 Garantir que "indisponível" é estado e nunca exceção, que não troca de provedor sozinha e que não toca em conversão, índice nem busca
- [x] 4.3.4 Escrever `tests/test_llm_availability.py` percorrendo chave × aviso × estados do Ollama e a persistência da escolha (quickstart cenário 10), incluindo "chave removida com remoto escolhido fica indisponível, sem trocar para o local"

### 4.4 Rotas `/v1/assistant` e integração em `Services` `[C]`

Ref: contracts/assistant-http.md; spec FR-003, FR-004, FR-006, FR-013, FR-025, FR-028; plan SEC-01, SEC-02. Depende de 2.3, 2.5, 3.3, 4.1, 4.2, 4.3

- [x] 4.4.1 Criar `src/artigo2md/api/routes/assistant.py` e registrá-lo em `api/routes/__init__.py`, com modelos Pydantic `extra="forbid"` na entrada e serialização explícita na saída (`to_json`)
- [x] 4.4.2 Implementar `PUT`, `DELETE` e `GET /v1/assistant/credential`: normalização, recusa de chave vazia, longa ou com controle, `DELETE` idempotente, resposta só com `present`, `suffix` e `delivered_at`, e a chave jamais devolvida
- [x] 4.4.3 Implementar `GET /v1/assistant/notice` e `PUT /v1/assistant/notice-acceptance` (versão divergente em 409 `invalid_transition`, banco fora em 503 `database_unavailable`, erro de leitura devolvendo `accepted: false`)
- [x] 4.4.4 Implementar `GET` e `PUT /v1/assistant/settings` com validação `^[A-Za-z0-9._:-]{1,128}$`, aceitando `remote_model` fora da tabela de preços (custo futuro `unknown`)
- [x] 4.4.5 Implementar `GET /v1/assistant/availability` e `GET /v1/assistant/local-provider` (sonda de 4 s a partir do container)
- [x] 4.4.6 Estender `api/deps.py` (`Services`) com o cofre, a fábrica de provedores e o repositório do assistente, sem importar `artigo2md.llm` quando o assistente não é usado
- [x] 4.4.7 Proibir qualquer log do valor da chave, do token e do conteúdo; erros do provedor passam pelo mascaramento

### 4.5 Testes de API do assistente `[A]`

Ref: quickstart cenários 3, 4, 10, 11, 12; spec SC-002, SC-009; tests/test_api_*.py existentes

- [x] 4.5.1 Criar `tests/test_api_assistant.py` cobrindo cada rota: sucesso, token ausente e errado (401), `Origin` (403), `Host` externo (400), token não configurado (503 e resto da API normal), `DELETE` repetido, versão de aviso divergente (409) e banco indisponível
- [x] 4.5.2 Provar o cenário 4: nada é entregue sem token; com token certo e sem `Origin`, 200 com `suffix` e sem a chave; reiniciar a aplicação de teste devolve `credential_not_delivered`
- [x] 4.5.3 Provar o cenário 3 (SC-002): chave de teste reconhecível percorre entrega, pedido com sucesso, 401 do provedor falso com a chave no corpo, troca e remoção; busca do valor literal no repositório, no despejo do banco de teste, nos logs capturados e nas respostas HTTP encontra zero ocorrências
- [x] 4.5.4 Estender `tests/test_api_logging_hygiene.py` e `tests/test_api_contract_coverage.py` para as rotas novas
- [x] 4.5.5 Escrever o teste de roundtrip real opt-in (`ARTIGO2MD_STACK=1`, quickstart cenário 12): cada payload real é comparado com o `contracts/assistant-http.md` e nenhum log do container contém a chave

### 4.6 Stack: variável do token, licenças e documentação da imagem `[A]`

Ref: plan "Source Code" (stack/compose.yaml, stack/.env.example, stack/up.sh, stack/THIRD_PARTY_LICENSES.md); spec FR-027, FR-028; research D1, S19

- [x] 4.6.1 Passar `ARTIGO2MD_API_APP_TOKEN` ao serviço da API em `stack/compose.yaml`, sem `extra_hosts` (research D7), com a porta da API mantida só em `127.0.0.1`
- [x] 4.6.2 Documentar a variável em `stack/.env.example` (sem valor) e fazer `stack/up.sh` gerar o token na primeira subida quando ausente, com permissão `0600` no `.env`, sem imprimi-lo
- [x] 4.6.3 Registrar em `stack/THIRD_PARTY_LICENSES.md` a árvore de licenças do `httpx` na imagem da API (resultado de 2.1.2)
- [x] 4.6.4 Estender os testes de infraestrutura existentes (`tests/test_infra.py`) para conferir a variável no compose, o `.env.example` e a ausência do valor do token em arquivos versionados

---

## FASE 5 - App nativo (Rust): Keychain, entrega, diagnóstico e guia

### 5.1 Dependência `security-framework` e `KeyStore` com Keychain `[C]`

Ref: spec FR-003, FR-004, FR-027; research D5, S17, S18; data-model KeychainEntry; contracts/desktop-assistant.md "Regras do núcleo Rust"

- [x] 5.1.1 Acrescentar `security-framework` fixado em `=3.7.0` a `desktop/src-tauri/Cargo.toml`, atualizar `Cargo.lock` e reconferir licenças da árvore (MIT OR Apache-2.0, S17); comparar com a árvore já registrada na research D5 e anotar qualquer divergência na research
- [x] 5.1.2 Criar `desktop/src-tauri/src/assistant/mod.rs` e `keychain.rs` com o trait `KeyStore` e a implementação real (serviço `artigo2md`, conta `anthropic-api-key`, funções de senha genérica da S18)
- [x] 5.1.3 Normalizar a chave (pontas) e recusar vazia; `Keychain` indisponível ou bloqueado devolve erro `keychainUnavailable` (forma canônica de `ErrorCode`, tarefa 8.5.1) ("Não foi possível guardar a chave com segurança."), nunca grava em outro lugar
- [x] 5.1.4 Manter a chave lida em `stack::secret::Secret` (sem `Debug`, `Display`, `Serialize`) e registrá-la no `Masker` antes de qualquer chamada HTTP
- [x] 5.1.5 Implementar o `KeyStore` falso em memória para testes e `cargo test --locked` com guardar, substituir, remover, consultar (`present`, `suffix`), recusa de chave vazia e Keychain indisponível
- [x] 5.1.6 Escrever teste do Keychain real atrás de `ARTIGO2MD_KEYCHAIN=1` (manual - operador, pede acesso ao Keychain)

### 5.2 Token do app no arquivo de ambiente da stack `[A]`

Ref: contracts/desktop-assistant.md "Regras do núcleo Rust"; research D6; desktop/src-tauri/src/stack/env_file.rs

- [x] 5.2.1 Gerar `ARTIGO2MD_API_APP_TOKEN` na primeira execução e acrescentá-lo a um `stack/.env` existente que não o tenha, na mesma rotina que trata `ARTIGO2MD_DATA_DIR`, com permissão `0600`
- [x] 5.2.2 Garantir que o token não aparece em log, em mensagem de erro nem no `Masker` de saída
- [x] 5.2.3 Escrever testes de `env_file.rs`: arquivo ausente, arquivo existente sem o token, com o token (preservado), permissões e valor aleatório com comprimento mínimo definido pelo teste

### 5.3 Rotas `/v1/assistant` no cliente HTTP do app `[A]`

Ref: contracts/assistant-http.md; desktop/src-tauri/src/api_client.rs e api_types.rs

- [x] 5.3.1 Acrescentar a `api_types.rs` os tipos serde (snake_case) de credencial, aviso, configurações, disponibilidade e sonda do container
- [x] 5.3.2 Acrescentar a `api_client.rs` as chamadas com `Authorization: Bearer` do token do app e sem enviar `Origin`
- [x] 5.3.3 Mapear os erros `app_token_invalid`, `assistant_not_configured` e `credential_invalid` para `AppError` com mensagem em português
- [x] 5.3.4 Escrever testes com `test_http.rs` para cada chamada, incluindo erro 401, 503 e corpo inesperado (campo ausente vira erro, nunca valor inventado)

### 5.4 Entrega e reentrega da chave (`delivery.rs`) `[C]`

Ref: spec FR-028, US2-6, US2-7; research D6; plan SEC-01; contracts/desktop-assistant.md "Reentrega"; checklists CHK048, CHK051, CHK055

- [x] 5.4.1 Entregar a chave por `PUT /v1/assistant/credential` ao subir a stack (depois de `/health` `ok`) e a cada mudança (guardar, substituir, remover), sem argumento de linha de comando, ambiente persistido nem arquivo
- [x] 5.4.2 Reentregar quando `GET /v1/assistant/availability` trouxer `credential_not_delivered` com chave no Keychain e quando o `suffix` de `GET /v1/assistant/credential` divergir do da chave do Keychain, registrando o evento no log do app sem valores (SEC-01)
- [x] 5.4.3 Chamar `DELETE /v1/assistant/credential` quando não há chave no Keychain e há chave presente na API
- [x] 5.4.4 Com a stack fora do ar, guardar a chave e deixar a entrega pendente (`delivered: false`) até a próxima subida
- [x] 5.4.5 Escrever testes com `KeyStore` falso e servidor HTTP de teste: entrega, troca, remoção, reentrega depois de reinício da API, divergência de sufixo, stack fora do ar e ausência da chave em qualquer log capturado

### 5.5 Diagnóstico do Ollama (`ollama.rs`) `[A]`

Ref: spec FR-019, FR-020, SC-006; research D8, D9; data-model OllamaDiagnosis; checklists CHK068, CHK070. Depende de 1.2, 1.3

- [x] 5.5.1 Detectar a instalação: `ollama` resolvido por `stack::locate` e, conforme 1.3, o pacote do app em `/Applications`
- [x] 5.5.2 Consultar `http://127.0.0.1:11434/api/version` e `/api/tags` com `reqwest` sem proxy e sem redirecionamento, tempo-limite total de 5 s, conferindo o formato de `/api/version` (outro serviço na porta é `unreachable`)
- [x] 5.5.3 Classificar as cinco situações (`not_installed`, `installed_stopped`, `running_no_models`, `ready`, `unreachable`) e, com a stack no ar, combinar com `GET /v1/assistant/local-provider` para `container_reachable` e o tipo de runtime
- [x] 5.5.4 Listar os modelos com `tools` (`supported`/`unsupported`/`unknown`, conforme 1.2) e `streaming`
- [x] 5.5.5 Garantir que nada é iniciado, baixado ou instalado e que não há conexão fora do loopback
- [x] 5.5.6 Escrever testes (quickstart cenário 8) com servidor local simulado para as cinco situações, porta sem resposta terminando em até 5 s, formato inesperado e falha só da sonda do container

### 5.6 Conteúdo do guia (`guide.rs`) `[A]`

Ref: spec FR-021, US6-6, SC-007; research D9 (tabela do guia), S13; checklists CHK061, CHK069

- [x] 5.6.1 Embutir os passos do guia como dado versionado no app (`id`, `title`, `body`, `copyable`, `source_url`) a partir da tabela da research D9: requisito, instalar, iniciar e obter modelo, em português para pessoas não técnicas
- [x] 5.6.2 Selecionar o passo conforme a situação diagnosticada, incluindo o texto "indisponível neste runtime" sem sugerir contorno
- [x] 5.6.3 Garantir que nenhum passo orienta expor o Ollama fora do loopback (`OLLAMA_HOST=0.0.0.0` não aparece) nem recomenda modelo nem afirma suporte a ferramentas
- [x] 5.6.4 Escrever testes: todo passo tem `source_url` (passo sem fonte é recusado), conteúdo funciona sem rede, endereços e comandos estão em `copyable`, e busca textual não acha `0.0.0.0` nem `OLLAMA_HOST`

### 5.7 Comandos Tauri `[A]`

Ref: contracts/desktop-assistant.md "Comandos"; spec FR-004, FR-019..FR-021. Depende de 1.7, 5.1, 5.3, 5.4, 5.5, 5.6

- [x] 5.7.1 Criar `assistant/commands.rs` com `assistant_key_save`, `assistant_key_remove`, `assistant_key_status`, `ollama_diagnose`, `ollama_guide` e, conforme 1.7, `assistant_settings_get` e `assistant_local_model_set`
- [x] 5.7.2 Registrar o módulo e os comandos em `lib.rs`, sem devolver a chave em nenhuma saída
- [x] 5.7.3 `assistant_local_model_set` lê as configurações atuais e grava só `local_model` por `PUT /v1/assistant/settings`, validando o nome com a regra `^[A-Za-z0-9._:-]{1,128}$`
- [x] 5.7.4 Escrever testes dos comandos com `KeyStore` falso e servidor HTTP de teste (sucesso, Keychain indisponível, stack fora do ar, nome de modelo inválido)
- [x] 5.7.5 Rodar `cargo test --locked` em `desktop/src-tauri` com `~/.cargo/bin` no `PATH` e registrar o resultado

---

## FASE 6 - Interface Svelte: tela mínima do assistente local

### 6.1 Módulo TypeScript `assistant.ts` `[A]`

Ref: contracts/desktop-assistant.md; plan "Source Code"; desktop/src/lib/api.ts e types.ts

- [x] 6.1.1 Criar `desktop/src/lib/assistant.ts` com os tipos (`OllamaDiagnosis`, `LocalModel`, `GuideStep`, configurações) e as chamadas dos comandos de 5.7
- [x] 6.1.2 Mapear os erros dos comandos para mensagens em português já existentes (`messages.ts`) sem repassar a chave
- [x] 6.1.3 Escrever `desktop/tests/assistant.test.ts` com `invoke` simulado para cada chamada, incluindo erro de Keychain e stack fora do ar

### 6.2 Componente `AssistantSettings.svelte` `[A]`

Ref: contracts/desktop-assistant.md "Tela mínima"; checklists/ux.md CHK068-CHK077; spec FR-019..FR-021; memória do projeto (disposição estilo JetBrains). Depende de 1.7

- [x] 6.2.1 Criar `desktop/src/components/AssistantSettings.svelte` que mostra o estado do diagnóstico, a lista de modelos com as capacidades e o passo do guia correspondente ao estado
- [x] 6.2.2 Implementar os estados de carregamento e de falha definidos em 1.7.1 e o botão "Verificar de novo" com nova verificação quando a janela voltar ao foco (1.7.2)
- [x] 6.2.3 Mostrar endereços e comandos em campo de texto copiável, somente-leitura, com rótulo e botão "Copiar", sem abrir navegador nem executar nada
- [x] 6.2.4 Implementar o seletor de modelo local da lista diagnosticada (1.7.4), desabilitado quando o estado não é `ready`, gravando por `assistant_local_model_set`
- [x] 6.2.5 Aplicar os requisitos de acessibilidade de 1.7.3: foco por teclado, rótulos, região `aria-live` para mudança de estado, contraste dos tokens do app
- [x] 6.2.6 Escrever testes de componente (vitest) para as cinco situações, carregamento, falha, atualização, cópia, seletor e navegação por teclado

### 6.3 Integração em `SettingsView.svelte` e conferência visual `[M]`

Ref: plan "Source Code"; desktop/src/components/SettingsView.svelte; memória "Ambiente de verificação do desktop"

- [x] 6.3.1 Incluir a seção "Assistente local" em `SettingsView.svelte`, sem tela de chave nem de aviso (da `desktop-chat`)
- [x] 6.3.2 Conferir o contrato `desktop/tests/contract.test.ts` e ajustar se ele enumera comandos
- [x] 6.3.3 Rodar `npm test` em `desktop/` e registrar o resultado
- [x] 6.3.4 Conferir visualmente a seção com Chrome headless e IPC simulado (cada uma das cinco situações) e registrar o resultado

---

## FASE 7 - Verificação, documentação e fechamento

### 7.1 Isolamento e não regressão (FR-024, SC-009) `[A]`

Ref: spec FR-024, SC-009; quickstart cenário 11; plan Constraints

- [x] 7.1.1 Rodar a suíte existente sem chave e sem Ollama e conferir que passa sem alteração de teste preexistente
- [x] 7.1.2 Rodar `uv run artigo2md doctor` e conferir comportamento idêntico ao anterior
- [x] 7.1.3 Conferir pelo teste de 2.1.4 que `convert`, `serve`, `doctor` e `worker` não importam `artigo2md.llm` nem `httpx`
- [x] 7.1.4 Rodar `uv run pytest` completo e registrar totais

### 7.2 Provedores reais e runtimes (opt-in) `[M]`

Ref: quickstart cenário 13; spec FR-026, SC-008; research D4, D7 (manual - operador)

- [x] 7.2.1 (manual - operador) Rodar com `ARTIGO2MD_ANTHROPIC=1` e a chave do operador: pedido simples, streaming e ferramenta; registrar o `usage` real observado e confrontar com os campos de 1.1 Feito em 2026-12-08 com o teste opt-in `tests/test_llm_anthropic_real.py` (chave do operador lida do ambiente; `3 passed`, nenhuma saída contém a chave). Os campos de 1.1 vieram como a research D4 prevê (`service_tier`/`speed` `standard`, `inference_geo` `global`, divisão de `cache_creation` presente e zerada), e o custo saiu `computed`. Registro na research D4, "Conferência em campo".
- [x] 7.2.2 (manual - operador) Rodar com `ARTIGO2MD_OLLAMA=1` e `ARTIGO2MD_STACK=1`: sonda do container em cada runtime disponível (Docker Desktop, OrbStack, colima), registrando o resultado observado na research D7 sem mudar o comportamento
- [x] 7.2.3 Conferir que os testes reais ficam pulados sem as variáveis e que a suíte padrão não toca na rede (SC-008)

### 7.3 Documentação do assistente `[A]`

Ref: plan "Source Code" (README.md, desktop/README.md); spec FR-021, FR-022; constitution princípio I; plan SEC-07

- [x] 7.3.1 Acrescentar ao `README.md` a seção do assistente: o que sai da máquina e o que não sai, onde a chave vive (Keychain e memória da API), custo real por mensagem, modo local com Ollama e variáveis de ambiente opt-in
- [x] 7.3.2 Avisar no README que `ARTIGO2MD_LLM_DEBUG=1` grava conteúdo no log do container (SEC-07)
- [x] 7.3.3 Acrescentar ao `desktop/README.md` a seção do assistente local (diagnóstico, guia, `ARTIGO2MD_KEYCHAIN=1`)
- [x] 7.3.4 Atualizar o mapa do repositório do `CLAUDE.md` com `src/artigo2md/llm/` e a regra "só importado pela API", e `docs/roadmap.md` com o status do item 11
- [x] 7.3.5 Conferir que nenhum texto da documentação orienta expor o Ollama fora do loopback

### 7.4 Quickstart ponta a ponta e atualização dos checklists `[A]`

Ref: quickstart cenários 1-13; checklists/*.md; spec SC-001..SC-009

- [x] 7.4.1 Executar os cenários 1 a 12 do quickstart e registrar o resultado de cada um, com o teste que o cobre (cenários 1 a 11 registrados no quickstart; o 12 exige a stack no ar e fica para o operador)
- [x] 7.4.2 Conferir cada critério SC-001..SC-006, SC-008 e SC-009 contra os testes e registrar evidência; SC-007 fica para a `desktop-chat` ou teste de usabilidade (CHK012)
- [x] 7.4.3 Atualizar `checklists/*.md` marcando os gaps fechados pelas tarefas da FASE 1 e mantendo abertos os `{humano}`

### 7.5 Gate final de testes e revisão de segurança `[C]`

Ref: constitution princípio IV; CLAUDE.md "Regras do projeto"; plan "Segurança"

- [x] 7.5.1 Rodar `uv run pytest` e conferir que está verde
- [x] 7.5.2 Rodar `cargo test --locked` em `desktop/src-tauri` (com `~/.cargo/bin` no `PATH`) e `npm test` em `desktop/` e conferir que estão verdes
- [x] 7.5.3 Conferir cada medida SEC-01..SEC-08 do plan contra o código e os testes, e registrar achados novos como tarefas
- [x] 7.5.4 Buscar o valor literal de uma chave de teste e do token do app no repositório, nos arquivos de configuração do app e nos logs gerados (SC-002) e registrar zero ocorrências
- [x] 7.5.5 (achado, decisão do operador) Impedir que `.claude/enforcement-log.jsonl` (guarda chaves e tokens fictícios de teste) e `.claude/feature-00c-state/` entrem em commit, por exemplo no `.gitignore`; ver `closing.md`

### 7.6 Fechamento da feature e itens abertos `[M]`

Ref: checklists `{humano}`; docs/roadmap.md

- [x] 7.6.1 Listar no relatório final os itens `{humano}` abertos (CHK012, CHK027, CHK028, CHK034, CHK067, CHK078) com o impacto de cada um
- [x] 7.6.2 Atualizar o status da feature no `docs/roadmap.md` e na `spec.md` (Status) conforme o resultado dos gates
- [x] 7.6.3 Registrar as obrigações entregues às features `chat-engine` (SEC-06, interface Python) e `desktop-chat` (tela de chave e aviso, escolha de provedor)

---

## Matriz de Dependencias

```mermaid
flowchart TD
    F1[Fase 1 - Requisitos e fontes]
    F2[Fase 2 - Fundacao Python]
    F3[Fase 3 - Provedores e contrato]
    F4[Fase 4 - Persistencia, API e stack]
    F5[Fase 5 - App nativo Rust]
    F6[Fase 6 - Interface Svelte]
    F7[Fase 7 - Verificacao e fechamento]

    F1 --> F2
    F1 --> F3
    F1 --> F5
    F1 --> F6
    F2 --> F3
    F3 --> F4
    F4 --> F5
    F5 --> F6
    F4 --> F7
    F5 --> F7
    F6 --> F7
```

## Resumo Quantitativo

| Fase | Tarefas | Subtarefas | Criticidade |
|------|---------|------------|-------------|
| 1 - Requisitos: gaps dos checklists e releitura de fontes | 8 | 35 | A |
| 2 - Fundação Python | 5 | 24 | C |
| 3 - Provedores, fábrica e suíte de contrato | 5 | 30 | C |
| 4 - Persistência, rotas e stack | 6 | 30 | C |
| 5 - App nativo (Rust) | 7 | 33 | C |
| 6 - Interface Svelte | 3 | 13 | A |
| 7 - Verificação, documentação e fechamento | 6 | 22 | C |
| **Total** | **40** | **187** | - |

## Escopo Coberto

| Item | Descricao | Fase |
|------|-----------|------|
| FR-001, FR-007, FR-008, FR-010, FR-014 | Interface única, streaming, cancelamento, ferramentas e capacidades | 2, 3 |
| FR-002, FR-013 | Claude Haiku pela API da Anthropic, modelo configurável | 3, 4 |
| FR-003, FR-004, FR-028 | Chave no Keychain, entrega à API por loopback, cofre em memória | 2, 4, 5 |
| FR-005, FR-006 | Portões de chave e aviso, versão do aviso, fail-closed | 2, 3, 4 |
| FR-009, FR-011, FR-012 | Erros tipificados, destinos fixos, mascaramento e higiene de log | 2, 3, 4 |
| FR-015..FR-018 | Tabela de preços, custo real, desconhecido, indisponível e local | 1, 2 |
| FR-019..FR-022, FR-029 | Diagnóstico, guia, escolha do modelo local, Ollama só em loopback, sonda do container | 1, 3, 5, 6 |
| FR-023..FR-025 | Disponibilidade, isolamento do restante do app, escolha persistida | 1, 4 |
| FR-026, FR-027 | Testes sem rede e sem chave, licenças | 2, 3, 7 |
| Gaps dos checklists | CHK006, CHK019, CHK046, CHK066, CHK074-CHK077 | 1 |
| Medidas de segurança | SEC-01..SEC-08 do plan | 3, 4, 5, 7 |
| Tier de entrega usado na geração deste backlog | Não informado nos `args` (feature-00c não propaga o tier): backlog completo; log de autenticação e trilha de auditoria não são omitidos em nenhum tier | - |

## Escopo Excluido

| Item | Descricao | Motivo |
|------|-----------|--------|
| Aba "Assistente", tela de chave e aviso, escolha de provedor | Interface completa do chat e da configuração da chave com o aviso | Fica para a `desktop-chat` (spec, fronteira de escopo) |
| Conversas, contexto do índice, ciclo de decisão de ferramentas, citações, ações propostas, SEC-06 | Lógica do chat | Fica para a `chat-engine`; a obrigação SEC-06 é registrada no roadmap (1.6) |
| Embeddings, índice e busca | Independem do Ollama e são locais | Fora de escopo (briefing, spec) |
| Acesso externo ao chat (Exceção B) | Aviso e aceite próprios | Fica para a `chat-gateway` |
| Provedores além de Anthropic e Ollama | Qualquer outro LLM | Fora de escopo (spec) |
| CHK012 | Protocolo de teste e responsável de SC-007 (4 de 5 usuários) | `{humano}`: aberto, decisão do operador |
| CHK027 | Quem valida os contratos marcados PROPOSTA e quando | `{humano}`: aberto, decisão do operador; os contratos são validados durante a execução das FASES 3 a 5 |
| CHK028 | Suficiência do conteúdo mínimo do aviso para a `desktop-chat` | `{humano}`: aberto, decisão do operador |
| CHK034 | Mensagem distinta para HTTP 402, 403 e 529 da Anthropic | `{humano}`: aberto; enquanto isso, caem em `provider_error` com mensagem mascarada |
| CHK067 | Aprovação do risco residual (atacante local com execução como o usuário; sufixo comparável) | `{humano}`: aberto, decisão do operador |
| CHK078 | Profundidade do guia para pessoas não técnicas | `{humano}`: aberto, depende de teste de usabilidade |

## FASE 8 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 8.1 Repassar ao container da API as variáveis de tempo-limite e limites do LLM `[C]`

Ref: task 4.2 (spec FR-009; research D12) · tipo: `partial` · severidade: `HIGH`

A API lê `ARTIGO2MD_LLM_CONNECT_TIMEOUT_S`, `ARTIGO2MD_LLM_READ_TIMEOUT_S`, `ARTIGO2MD_LLM_MAX_REQUEST_CHARS` e `ARTIGO2MD_LLM_MAX_TOKENS_CAP` (`src/artigo2md/api/settings.py`) e o `README.md` orienta ajustá-las, mas o bloco `environment:` do serviço `api` em `stack/compose.yaml` não as repassa: na stack implantada elas não têm efeito.

- [x] 8.1.1 Acrescentar as quatro variáveis ao `environment:` do serviço `api` em `stack/compose.yaml` (com padrão vazio, sem valor fixo novo), documentá-las em `stack/.env.example` e cobrir com teste em `tests/test_stack_files.py`

<!-- converge-key: afaa17d9bc97 -->

### 8.2 Tornar o modo de diagnóstico do LLM acionável na stack `[C]`

Ref: task 3.4 (3.4.5; spec FR-012; plan SEC-05, SEC-07) · tipo: `partial` · severidade: `HIGH`

O modo de diagnóstico (`ARTIGO2MD_LLM_DEBUG=1`) não pode ser ligado na stack: `src/artigo2md/llm/_base.py` lê `os.environ` direto e ignora `AssistantConfig.debug` (`src/artigo2md/api/settings.py`), `stack/compose.yaml` não repassa a variável e o logger `artigo2md.llm.debug` não recebe nível, então seus registros `.debug()` são descartados na configuração padrão do uvicorn. O `README.md` promete que a variável grava o conteúdo no log do container.

- [x] 8.2.1 Fazer o diagnóstico seguir uma única fonte (`AssistantConfig.debug`), repassar `ARTIGO2MD_LLM_DEBUG` em `stack/compose.yaml` e dar nível ao logger `artigo2md.llm.debug` quando ligado, mantendo o mascaramento da chave e o padrão desligado; cobrir com teste

<!-- converge-key: 549b92e8e6e2 -->

### 8.3 Reentregar a chave depois de cada `/health` ok, não só na transição `[C]`

Ref: task 5.4 (spec FR-028, US2-6, US2-7; plan SEC-01; contracts/desktop-assistant.md "Reentrega") · tipo: `contradicts` · severidade: `HIGH`

O contrato manda reconciliar depois de cada `/health` `ok` (disponibilidade com `credential_not_delivered` ou `suffix` divergente). Em `desktop/src-tauri/src/assistant/commands.rs`, `after_health_check` usa `SYNCED_SINCE_HEALTHY.swap(true)` e só reconcilia na transição de fora do ar para no ar: um reinício do container entre duas consultas, ou uma chave trocada por outro processo durante a sessão, não é detectado até o próximo reinício do app.

- [x] 8.3.1 Corrigir `after_health_check` em `desktop/src-tauri/src/assistant/commands.rs` para conferir disponibilidade e sufixo a cada `/health` ok (reconciliando só quando houver divergência), com testes de reinício da API sem `/health` falho e de sufixo trocado no meio da sessão

<!-- converge-key: af22bff6e199 -->

### 8.4 Diagnóstico com o Ollama fora da porta padrão: porta configurável pelo usuário `[A]`

Ref: task 5.5 (spec FR-019, FR-030 e caso de borda "porta diferente da padrão") · tipo: `contradicts` · severidade: `MEDIUM`

A spec pedia "não alcançável" para o Ollama em outra porta, mas nenhuma fonte local confiável distingue "Ollama em outra porta" de "parado" (research D9; block-003). Decisão do operador (dec-047): o usuário informa a porta. Campo em Configurações só para a porta do Ollama (padrão 11434), host fixo em `127.0.0.1`; o diagnóstico testa só a porta configurada; sem resposta e com o executável presente é "instalado e parado", com dica para conferir a porta; a API usa a mesma porta. A tarefa original (distinguir `unreachable` por sinal local) foi substituída por estas subtarefas.

- [x] 8.4.1 Ajustar `spec.md` (caso de borda, FR-019, novo FR-030 e clarificação), `research.md` (D7 e D9), `data-model.md`, `contracts/desktop-assistant.md`, `contracts/llm-interface.md`, `plan.md`, `quickstart.md`, `README.md`, `desktop/README.md` e `CLAUDE.md` conforme dec-047
- [x] 8.4.2 API: `ARTIGO2MD_OLLAMA_PORT` em `AssistantConfig.ollama_port` (`api/settings.py`; ausente, vazia ou inválida = 11434, aviso só com o nome da variável), `LLMDeps.ollama_port` e `OllamaEndpoints` em `llm/ollama.py` (host fixo, porta validada antes de qualquer conexão), repasse em `stack/compose.yaml`, documentação em `stack/.env.example` e validação em `stack/up.sh`; testes em `tests/test_api_settings.py`, `tests/test_llm_ollama.py`, `tests/test_api_assistant.py`, `tests/test_stack_files.py` e `tests/test_stack_scripts.py`
- [x] 8.4.3 Núcleo Rust: chave opcional `ARTIGO2MD_OLLAMA_PORT` em `stack/env_file.rs` (leitura, validação, `EnvEdits.ollama_port`), `ollama_port`/`save_ollama_port` em `stack/config.rs`, comandos `assistant_ollama_port_get`/`assistant_ollama_port_set` (só a porta, `i64` validado 1 a 65535), diagnóstico e `assistant_local_model_set` usando a porta configurada, `OllamaDiagnosis.port` e o passo de guia `check_port` para "instalado e parado"; testes de validação, persistência, diagnóstico com porta customizada e a dica
- [x] 8.4.4 Interface: campo "Porta do Ollama" em `AssistantSettings.svelte` (validação, aviso de reinício da infraestrutura, campo desligado sem `stack/.env`, endereço consultado, dica em "instalado e parado"), `assistant.ts` (`parseOllamaPort`, chamadas) e `messages.ts`; testes em `desktop/tests/assistant-settings.test.ts`, `assistant.test.ts` e `security-config.test.ts`

> **Bloqueio humano (onda-014) resolvido na onda-015**: block-003 respondido (dec-047); não foi presumido nenhum sinal de processo, `launchd` ou varredura de portas.

<!-- converge-key: 9250627ffffd -->

### 8.5 Alinhar o código de erro do Keychain indisponível entre contrato e código `[C]`

Ref: task 5.1 (5.1.3; spec FR-003, FR-004; contracts/desktop-assistant.md) · tipo: `contradicts` · severidade: `HIGH`

O contrato e a tarefa 5.1.3 nomeiam o erro `keychain_unavailable`, mas `desktop/src-tauri/src/error.rs` serializa `keychainUnavailable` (camelCase, como todo `ErrorCode`, que o mesmo contrato manda seguir). A mensagem em português está correta.

- [x] 8.5.1 Decidir a forma canônica e alinhar: preferencialmente corrigir o texto de `contracts/desktop-assistant.md` para `keychainUnavailable` (convenção de `ErrorCode`); se a decisão for mudar o código, ajustar `desktop/src-tauri/src/error.rs`, `desktop/src/lib/messages.ts` e os testes de contrato

<!-- converge-key: 173fda55e6d0 -->

### 8.6 Estreitar a exceção do guarda de comandos em `project_commands.rs` ao `assistant_key_remove` `[A]`

Ref: task 5.7 (dec-038; contracts/desktop-assistant.md "Comandos") · tipo: `contradicts` · severidade: `MEDIUM`

A dec-038 justificou a exceção só para o nome `assistant_key_remove`, mas `desktop/src-tauri/src/project_commands.rs` descarta toda linha com `assistant::commands::` antes de aplicar o guarda, isentando todos os comandos do assistente de todas as palavras proibidas (delete, remove, cancel, retry, reprocess, engine, history, events, stream). A lista fechada dos 7 comandos é fixada por teste em `assistant/commands.rs`, mas o guarda em si ficou mais largo que o declarado.

- [x] 8.6.1 Corrigir o guarda em `desktop/src-tauri/src/project_commands.rs` para isentar só o literal `assistant_key_remove` (e só da palavra `remove`), mantendo as demais palavras proibidas valendo para os comandos do assistente; rodar `cargo test --locked`

<!-- converge-key: 4a76cad0157d -->

### 8.7 Estreitar a exceção do guarda em `security-config.test.ts` ao `assistant_key_remove` `[A]`

Ref: task 5.7 (dec-038; contracts/desktop-assistant.md "Comandos") · tipo: `contradicts` · severidade: `MEDIUM`

Em `desktop/tests/security-config.test.ts` a regex de prefixo `^assistant::commands::` permite `remove` em qualquer comando do assistente, não só em `assistant_key_remove`; o teste fixa a contagem (7), mas não os nomes.

- [x] 8.7.1 Corrigir `desktop/tests/security-config.test.ts` para isentar só o literal `assistant_key_remove` e fixar os 7 nomes do contrato; rodar `npm test` em `desktop/`

<!-- converge-key: 776ead01dd56 -->

### 8.8 Atualizar a versão da constitution citada no `CLAUDE.md` `[A]`

Ref: task 7.3 (7.3.4; achado de closing.md) · tipo: `contradicts` · severidade: `MEDIUM`

O mapa do repositório em `CLAUDE.md` ainda diz `constitution.md` (versão 1.2.0); `docs/constitution.md` está na versão 2.0.0 (Princípio I com as Exceções A e B que esta feature implementa). O `closing.md` registrou o achado sem tarefa.

- [x] 8.8.1 Corrigir em `CLAUDE.md` a versão citada da constitution para 2.0.0, sem outras mudanças

<!-- converge-key: eb2009801b30 -->
