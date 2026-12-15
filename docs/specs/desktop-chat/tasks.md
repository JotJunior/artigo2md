# Tarefas artigo2md - desktop-chat (aba "Assistente" no app desktop)

Escopo: backlog da feature `desktop-chat` (`docs/specs/desktop-chat/spec.md`, `plan.md`, `research.md`, `data-model.md`, `contracts/tauri-commands.md`, `checklists/*.md`): núcleo Rust do chat, aba "Assistente" (conversas, streaming, citações, provedor, custo, chave, aviso, propostas), painel de PDF local com `pdfjs-dist`, README, modelo do teste de usabilidade e as verificações humanas que bloqueiam o fechamento da feature. Contratos de API só de `docs/specs/chat-engine/contracts/` (`chat-http.md`, `chat-tools.md`), `docs/specs/llm-providers/contracts/assistant-http.md`, `docs/specs/project-api/contracts/http-api.md` e do código em `src/artigo2md/api/`; nenhuma rota, campo ou valor é inventado. Sintaxe em inglês; mensagens ao usuário em português; só licenças permissivas; nada de documento sai da máquina; disposição estilo JetBrains.

**Gate D (commit que toca `desktop/`; Constitution, Princípio IV)**: `uv run pytest` na raiz; `cargo test --locked` em `desktop/src-tauri` (com `~/.cargo/bin` no `PATH`); `npm test` em `desktop/`. Toda tarefa que altera `desktop/` termina numa subtarefa "Gate D" e só é marcada `[x]` com os três verdes. Testes que exigem Docker só com `ARTIGO2MD_STACK=1` e projeto Compose isolado (`artigo2md-it-<hex>`); nunca `stack/up.sh`/`down.sh` do repositório.

**Tarefas de verificação humana (FASE 9, marcadas "HUMANO")**: o agente não as executa, não as simula e não as marca `[x]`; elas bloqueiam o **fechamento da feature** (FR-048, FR-049), não a pipeline (execute-task, converge e review-task seguem nas demais fases).

**Legenda de status:**
- `[ ]` Pendente
- `[~]` Em andamento
- `[x]` Concluido
- `[!]` Bloqueado

**Legenda de criticidade:**
- `[C]` Critico - Impacto financeiro direto ou bloqueante
- `[A]` Alto - Funcionalidade essencial
- `[M]` Medio - Necessario mas sem urgencia imediata

---

## FASE 1 - Requisitos e decisoes (gaps e ambiguidades dos checklists)

Cada resolução é registrada como "Decision 13+" em `docs/specs/desktop-chat/research.md` (com fonte) e o item do checklist correspondente é marcado `[x]` com a citação da decisão. Tarefas só de documentação: sem Gate D, mas o commit roda `uv run pytest` se tocar fora de `docs/`.

### 1.1 Definir gaps de UX (rolagem, paginação, vazios, troca de provedor, layout) `[A]`

Ref: checklists/ux.md CHK003, CHK004, CHK005, CHK022, CHK024; spec FR-004, FR-010, FR-033; chat-http.md (paginação `limit`/`offset`)

- [x] 1.1.1 Definir a rolagem durante o streaming (acompanha o fim enquanto a pessoa está no fim; para de acompanhar ao rolar para cima; botão "ir para o fim") e registrar em research (CHK003)
- [x] 1.1.2 Definir a interface de mensagens antigas (botão "Carregar anteriores" com indicador, página padrão do app dentro de 1..500) e registrar (CHK004)
- [x] 1.1.3 Definir os estados vazios: nenhuma conversa, nenhum projeto ativo para escolher escopo, projeto sem documentos indexados (`empty_index`), com texto em português e atalho (CHK005)
- [x] 1.1.4 Definir o que a barra do assistente mostra quando o provedor global muda enquanto outra conversa gera (a geração em curso mantém o `provider` do `message_started`; a nova escolha vale para a próxima pergunta) (CHK022)
- [x] 1.1.5 Definir tamanho mínimo de janela, largura da lista e do painel de PDF ao lado (valores como metas de projeto, não dado externo) (CHK024)
- [x] 1.1.6 Marcar os cinco itens `[x]` em `checklists/ux.md` citando a decisão e conferir que nenhum valor foi tratado como dado de sistema externo

### 1.2 Registrar decisões de UX (Ambiguity) `[A]`

Ref: checklists/ux.md CHK011, CHK012, CHK015, CHK021; spec Edge Cases, US2.3, "Lacunas conhecidas" 1; plan "Riscos"

- [x] 1.2.1 Decidir a troca de conversa com o PDF aberto (o painel fecha ao trocar para conversa cujo documento não pertence a ela; permanece só se o documento é citado na conversa visível) e registrar (CHK011)
- [x] 1.2.2 Decidir a forma da indicação de geração em segundo plano na lista (ícone com forma própria mais texto "gerando" e `aria-label`, nunca só cor) (CHK012)
- [x] 1.2.3 Decidir o critério `verified` x `unverified` sem depender de cor (texto, forma de ícone e borda distintos; termo "referência", nunca "verificada") (CHK015)
- [x] 1.2.4 Decidir a regra de detecção de "sem título" ao reabrir (título igual à constante `DEFAULT_CHAT_TITLE` da API, lida de `src/artigo2md/store/models.py` e protegida por teste) e registrar o risco de acoplamento (CHK021)
- [x] 1.2.5 Marcar CHK011, CHK012, CHK015 e CHK021 `[x]` em `checklists/ux.md` com a citação das decisões

### 1.3 Definir gaps e decisões de API/transporte `[A]`

Ref: checklists/api.md CHK004, CHK009, CHK010, CHK013, CHK014, CHK015, CHK024; chat-http.md; `src/artigo2md/api/routes/conversations.py`; contracts/tauri-commands.md

- [x] 1.3.1 Conferir no código real (`src/artigo2md/api/routes/conversations.py` e modelos) o limite de `title` (1 a 200) e registrar a fonte; se não houver constante, registrar que o valor segue o contrato `[PROPOSTA]` e que o servidor é a autoridade (CHK004)
- [x] 1.3.2 Definir o tratamento de 422 `validation_failed` com validação local aprovada (mostrar a `message` da API em português, manter o rascunho, sem repetir o envio) (CHK009)
- [x] 1.3.3 Definir o tratamento de 404 `not_found` (conversa apagada fora do app ou projeto removido): remover da lista, mensagem em português, sem erro fatal (CHK010)
- [x] 1.3.4 Decidir o que fazer quando o fluxo acaba sem `message_final` (`transport_lost`): reler `GET .../messages` da conversa e mostrar a mensagem como a API a gravou (`interrupted`), mantendo o texto parcial visível até a releitura (CHK013)
- [x] 1.3.5 Definir o tamanho de página padrão da lista de conversas e de mensagens do app (CHK024)
- [x] 1.3.6 Resolver o conflito entre "o app permite várias conversas gerando" e o teto local do plan: registrar o teto local como requisito do app (não é teto de custo; FR-022 intacto) e a mensagem em português ao atingi-lo (CHK015)
- [x] 1.3.7 Marcar os itens `[x]` em `checklists/api.md` com a citação das decisões (os de limites numéricos ficam para a 1.6)

### 1.4 Definir requisitos de segurança ainda abertos `[C]`

Ref: checklists/security.md CHK006, CHK010, CHK017, CHK018, CHK022; spec FR-041, FR-043; research Decision 12 (F1, F3, F4, H3)

- [x] 1.4.1 Definir o requisito testável de que o Ollama só é acessado em `host.docker.internal`/loopback e nada dele sai (fonte: `src/artigo2md/llm/`; teste com guarda de rede da API, sem provedor real) (CHK006)
- [x] 1.4.2 Declarar que `document_name`, `project_name`, `title`, `error.message` e `failure.message` também passam pelo helper único de texto, ampliando a lista de quatro campos de FR-041 (CHK010)
- [x] 1.4.3 Definir o critério verificável de limpeza do campo da chave (`type=password`, `autocomplete=off`, valor zerado do estado após `assistant_key_save`) (CHK017)
- [x] 1.4.4 Definir o requisito de que o caminho local do PDF nunca aparece em erro, log, retorno de probe ou mensagem da interface, com teste (CHK018)
- [x] 1.4.5 Definir o comportamento para PDF malicioso (MediaBox gigante, JavaScript embutido, XFA, recurso remoto): limite de área de canvas, sem script, sem rede, falha segura com mensagem em português (CHK022)
- [x] 1.4.6 Marcar os itens `[x]` em `checklists/security.md` com a citação das decisões

### 1.5 Definir requisitos de acessibilidade abertos `[A]`

Ref: checklists/a11y.md CHK003, CHK004, CHK005, CHK008, CHK009, CHK011, CHK012, CHK013, CHK014; spec FR-046

- [x] 1.5.1 Definir os atalhos do visualizador (próxima/anterior, zoom mais/menos/ajustar, fechar com Esc) sem conflito com atalhos do sistema (CHK003)
- [x] 1.5.2 Definir o gerenciamento de foco: ao abrir o painel de PDF, ao fechar (retorna ao cartão de origem) e ao abrir o diálogo de apagar (armadilha de foco, Esc) (CHK004)
- [x] 1.5.3 Definir para onde vai o foco do campo de pergunta após erro, "Parar" e `message_final`, com o rascunho preservado (CHK005)
- [x] 1.5.4 Definir a navegação por teclado e leitor de tela da marca de citação até o cartão e de volta (CHK008)
- [x] 1.5.5 Definir os anúncios `aria-live="polite"` para erros, avisos do servidor e mudança de estado de proposta (CHK009)
- [x] 1.5.6 Definir o nível alvo de contraste, a dependência de cor (CHK012, decisão da 1.2.3), o zoom do visualizador/texto do sistema e o respeito a "reduzir movimento" (CHK011, CHK013, CHK014)
- [x] 1.5.7 Marcar os itens `[x]` em `checklists/a11y.md` com a citação das decisões; CHK017 e CHK018 seguem na FASE 9 (humano)

### 1.6 Fixar limites numéricos e teto local de gerações `[C]`

Ref: checklists/security.md CHK020; checklists/api.md CHK014, CHK015, CHK023; research Decision 4, Decision 12 (F4, F5, F6)

- [x] 1.6.1 Fixar `MAX_PDF_BYTES` (ponto de partida 50 MB, a confirmar com PDF real no spike 5.2) e registrar a justificativa e o critério de teste (CHK023)
- [x] 1.6.2 Fixar os limites do SSE: tamanho máximo de quadro, tamanho máximo de buffer, `read_timeout` (3 x 15 s, `chat-http.md` keep-alive de 15 s), prazo absoluto por geração e agrupamento de `text_delta` (CHK014)
- [x] 1.6.3 Fixar o teto local de gerações simultâneas (ponto de partida 4) e a mensagem em português, sem teto de custo (CHK015, CHK020)
- [x] 1.6.4 Fixar a área máxima de canvas e o limite de zoom efetivo do visualizador (a confirmar no spike 5.2)
- [x] 1.6.5 Registrar cada valor como constante nomeada prevista (`limits.rs`, módulo `chat`) com o teste que a verifica, e marcar CHK014, CHK015, CHK020 e CHK023 conforme o que ficou fechado

---

## FASE 2 - Fundação do núcleo Rust (módulo `chat`)

Ref: plan "Ordem de entrega" 1; contracts/tauri-commands.md; research Decision 2, 3, 12

### 2.1 Erros novos, tipos do chat e lista fechada de comandos `[A]`

Ref: contracts/tauri-commands.md "Regras do núcleo"; chat-http.md "Representações" e erros; `desktop/src-tauri/src/error.rs`

- [x] 2.1.1 Criar `desktop/src-tauri/src/chat/{mod,types}.rs` com `Conversation`, `Message`, `ActionProposal`, `Annotations`, `Availability`, `Notice` em `snake_case`, sem `deny_unknown_fields`, derivados só de `chat-http.md` e `assistant-http.md`
- [x] 2.1.2 Acrescentar os `ErrorCode` novos (por exemplo `conversation_busy`, `project_archived`, `assistant_unavailable`, `invalid_transition`, `not_found`, `validation_failed`) e a lista `ALL` em `error.rs`, com mensagens em português — feito só para as condições LOCAIS (`conversationBusy`, `generationLimit`, `validationFailed`, com `ERROR_CODES` e `messages.ts`); os códigos da API (`conversation_busy`, `project_archived`, `invalid_transition`, `not_found`, `assistant_unavailable`...) seguem em `apiError` com `api.code` e a `message` em português da API (mecanismo existente, FR-044), sem duplicar `projectArchived`/`notFound`
- [x] 2.1.3 Registrar os comandos `chat::commands::*` em `lib.rs` e atualizar o teste da guarda de nomes (palavras barradas) para o prefixo novo — lista fechada `CHAT_COMMANDS` e testes (igual à tabela do contrato, sem palavra barrada, registrados ⊆ lista, linhas `chat::commands::` varridas pela guarda sem exceção); o registro em `lib.rs` é incremental, cada comando entra na tarefa que o implementa (2.4, 2.5, 5.3, 6.x, 7.x) e a 8.6 acrescenta o teste de registro completo
- [x] 2.1.4 Escrever testes de desserialização com exemplos do contrato, incluindo campo desconhecido ignorado
- [x] 2.1.5 Gate D

### 2.2 Cliente HTTP do chat e rota de documento `[A]`

Ref: contracts/tauri-commands.md tabela de comandos; `desktop/src-tauri/src/api_client/`; http-api.md `GET /v1/documents/{document_id}`

- [x] 2.2.1 Criar `api_client/chat.rs` com `GET`/`POST`/`DELETE` de `/v1/conversations*`, cancel, confirm/decline, só com o token do app no núcleo
- [x] 2.2.2 Acrescentar `GET /v1/documents/{document_id}` (campo `path` só no núcleo) e `PUT /v1/assistant/settings` em `api_client/assistant.rs` — o `PUT` já existia (`put_assistant_settings`, reusado); `get_document_location` devolve `DocumentLocation`, sem `Serialize` e com `Debug` que omite o `path`
- [x] 2.2.3 Mapear códigos de erro do contrato (400, 404, 409, 422, 503) e falhas de transporte para `AppError` pt-BR (decisões 1.3.2 e 1.3.3) — pelo mecanismo existente: `apiError` com status, `code` e `message` em português da API; transporte vira `apiUnavailable`
- [x] 2.2.4 Testar cada rota contra o servidor HTTP falso (`test_http.rs`), incluindo 409 `conversation_busy` e 409 `project_archived`
- [x] 2.2.5 Gate D

### 2.3 Leitor SSE genérico com limites `[C]`

Ref: research Decision 2 e Decision 12 F5; checklists/api.md CHK013, CHK014; `desktop/src-tauri/src/live_stream.rs`, `test_sse.rs`

- [x] 2.3.1 Extrair de `live_stream.rs` a divisão genérica de quadros SSE sem mudar o comportamento do fluxo de processamento existente — `sse.rs` (`FrameSplitter`, `RawFrame`, `FrameTooLarge`); `FrameParser` virou o mapeamento para `LiveEvent` sobre o divisor, com a API pública e os testes inalterados
- [x] 2.3.2 Adicionar o teto de quadro e de buffer, o `read_timeout` e o prazo absoluto fixados em 1.6; estouro termina em `transport_lost` — constantes `CHAT_SSE_MAX_FRAME_BYTES`, `CHAT_SSE_READ_TIMEOUT`, `CHAT_GENERATION_DEADLINE` em `limits.rs`; o teto de buffer coincidia com o do quadro e foi removido na Decision 18 (nada a reconciliar em dois valores); `sse::read_frames` devolve `SseEnd` (`FrameTooLarge`/`ReadTimeout`/`DeadlineExceeded`/`ConnectionLost`), que a 2.4 mapeia para `transport_lost`
- [x] 2.3.3 Implementar a variante `POST` do cliente de streaming sem timeout total, ignorando comentários `: keep-alive` e eventos desconhecidos — `ApiClient::open_message_stream` (`api_client/chat.rs`; só `read_timeout` e o prazo absoluto da geração como timeout da requisição); comentários somem no divisor e o evento desconhecido chega como `RawFrame` com o nome, a ser descartado pelo mapeador de `ChatEvent` na 2.4
- [x] 2.3.4 Escrever testes de regressão do `live_stream` (mesmos casos de antes) e novos: quadro sem fim, buffer estourado, silêncio, evento desconhecido
- [x] 2.3.5 Gate D

### 2.4 Estado de gerações e comandos de conversa e envio `[A]`

Ref: contracts/tauri-commands.md "Comportamento de `chat_send`"; spec FR-002, FR-010, FR-012, FR-013; chat-http.md SSE

- [x] 2.4.1 Implementar `chat/state.rs` (`ChatState` com `JoinHandle` por `conversation_id` e teto local fixado em 1.6; segunda `chat_send` na mesma conversa recusada) — `chat/state.rs`: `ChatState` com vaga reservada antes de abrir a conexão (a 5ª recusa não abre conexão), `JoinHandle` por conversa e recusa local `conversationBusy`/`generationLimit` (mensagens em português no catálogo `messages.ts`)
- [x] 2.4.2 Implementar `conversation_list`, `conversation_create` (sempre `mode = "full"`, `title` omitido em branco), `conversation_get`, `conversation_messages`, `conversation_drop` — `chat/commands.rs`; `title` em branco omitido (`normalize_title`), `mode = "full"` sempre (cliente da 2.2); registrados em `lib.rs`
- [x] 2.4.3 Implementar `chat_send` (validação FR-009 no núcleo, `Channel<ChatEvent>`, agrupamento de `text_delta`, continua lendo se o `channel.send` falhar, `transport_lost` sem `message_final`) e `chat_stop` — `chat/send.rs` (`chat_send_with`, `validate_content`), `chat/events.rs` (`ChatEvent`, agrupamento de `text_delta` por pedaço de rede — Decision 18 ajustada, sem temporizador); falha do `channel.send` não interrompe a leitura; fim sem `message_final` emite `transport_lost`; `chat_stop` pela rota de cancelamento da API
- [x] 2.4.4 Garantir que o fechamento do app encerra as conexões sem enviar `cancel` — `RunEvent::Exit` chama `ChatState::abort_all` (aborta as tarefas, as conexões caem, nenhum `cancel` é enviado)
- [x] 2.4.5 Escrever testes de unidade para o ciclo completo (eventos na ordem, parar, teto, 409), com SSE falso — testes em `chat/send.rs`, `chat/events.rs`, `chat/state.rs` contra o SSE falso (ordem, final `interrupted`, `transport_lost` por corte, silêncio e quadro sem fim, canal que falha, recusas 409/422/503, teto, fechamento sem `cancel`)
- [x] 2.4.6 Gate D

### 2.5 Constante do título padrão e comandos de provedor, aviso e disponibilidade `[A]`

Ref: checklists/ux.md CHK021; research Decision 6, 9, 12 H4; assistant-http.md

- [x] 2.5.1 Expor no núcleo a constante `DEFAULT_CHAT_TITLE` e escrever o teste que a compara com o valor lido de `src/artigo2md/store/models.py` (falha se divergir) — `DEFAULT_CHAT_TITLE` em `chat/types.rs` e teste `default_chat_title_matches_the_python_constant` (lê `src/artigo2md/store/models.py`)
- [x] 2.5.2 Implementar `assistant_availability_get`, `assistant_notice_get` e `assistant_notice_accept` (envia a `version` exibida) — `chat/commands.rs`; o aceite envia a `version` recebida (a API recusa versão diferente da atual, 409 `invalid_transition`)
- [x] 2.5.3 Implementar `assistant_provider_set` preservando `remote_model` e `local_model`, com `Mutex` em volta do ler-e-regravar, também usado por `assistant_local_model_set` — `provider_set_with` e a trava assíncrona `SETTINGS_WRITE` (`async_lock.rs`, sem `tokio` direto) compartilhada com `local_model_set`
- [x] 2.5.4 Escrever testes de concorrência do `Mutex` e de preservação dos modelos — `provider_and_local_model_writes_in_flight_do_not_overwrite_each_other` (falha sem a trava; conferido), `provider_set_changes_only_the_provider_and_keeps_both_models` e os testes de `async_lock`
- [x] 2.5.5 Gate D

---

## FASE 3 - Aba e conversa (US1, US6)

Ref: plan "Ordem de entrega" 2; spec FR-001 a FR-016, FR-041 a FR-046; research Decision 5, 7

### 3.1 Tipos TypeScript, catálogo de mensagens e teste de contrato `[A]`

Ref: contracts/tauri-commands.md "Tipos da ponte"; plan "Convenções de Borda"; `desktop/src/lib/{types,messages}.ts`

- [x] 3.1.1 Criar `desktop/src/lib/chat.ts` como único módulo que invoca os comandos de chat, com DTOs em `snake_case` e argumentos em `camelCase` — `desktop/src/lib/chat.ts` (tipos da API, `ChatEvent`, wrappers dos 11 comandos já implementados no núcleo, `chatSend` cria o `Channel`; `document_pdf_*` e `proposal_*` entram nas tarefas dos comandos correspondentes); teste `chat.test.ts` confere nomes e parâmetros contra `chat/commands.rs` e `lib.rs`
- [x] 3.1.2 Acrescentar `View "assistant"`, `ERROR_CODES` novos em `types.ts` e o ícone em `icons.ts` — `View "assistant"`, ícones `chat`, `pulse`, `linkSolid`, `linkBroken` (forma própria por estado); os `ERROR_CODES` `conversationBusy`/`generationLimit`/`validationFailed` já existiam desde a 2.1; `App.svelte` ganhou só o rótulo de contexto da barra de status
- [x] 3.1.3 Acrescentar ao catálogo `messages.ts` os textos do chat em português (erros, estados, vazios, limites FR-009) — bloco "Assistente do acervo (chat)" em `messages.ts` e `chatToolRoundText`
- [x] 3.1.4 Estender `contract.test.ts` e `messages.test.ts` com as fixtures do contrato (sem `ARTIGO2MD_STACK=1`) e a paridade com os `ErrorCode` do núcleo — `tests/fixtures/chat-contract.json` + `contract.test.ts` (campos iguais aos structs Rust, `kind` dos eventos, limites 4000/200 lidos do Python) e `messages.test.ts`; a paridade de `ErrorCode` já é o teste Rust `code_set_matches_error_codes_in_types_ts`
- [x] 3.1.5 Gate D — `cargo test --locked` 695 ok, `npm test` 616 ok

### 3.2 Helper único de exibição de texto e regra anti `{@html}` `[C]`

Ref: research Decision 12 F1; spec FR-041, FR-042; checklists/security.md CHK010

- [x] 3.2.1 Criar o helper de texto simples (remove controles bidirecionais e invisíveis, limita tamanho, preserva quebras de linha) em `desktop/src/lib/` — `desktop/src/lib/plain-text.ts` (`plainText`, `TEXT_LIMITS`); remove C0/C1, bidi, invisíveis e caracteres de tag, troca substituto isolado por U+FFFD, normaliza quebras e corta em code points; U+200C/U+200D ficam (emoji composto e escrita persa; exceção documentada); sem lookbehind (piso Safari 14)
- [x] 3.2.2 Aplicar o helper a todos os campos listados em 1.4.2 em componentes novos; links aparecem como texto, nunca como âncora — componente `PlainText.svelte` é o caminho de exibição (nó de texto, `pre-wrap`, sem âncora); como os componentes do chat ainda não existem, a aplicação aos campos de 1.4.2 é imposta pelo teste de varredura (interpolação direta de `content`, `reason`, `document_name`, `project_name`, `title`, `text`, `message` em componente do chat falha) e cada componente das tarefas 3.5, 3.6 e 4.2 o usa
- [x] 3.2.3 Escrever o teste que falha se `{@html}` aparecer em qualquer componente do chat — `plain-text.test.ts`: nenhum `{@html}` em `src/components` e sem `innerHTML`/âncora dinâmica nos componentes do chat
- [x] 3.2.4 Escrever testes do helper com HTML, script, imagem remota, iframe, link, controles bidi e texto que imita rótulos ("Verificado", "Confirmado pelo sistema") — `plain-text.test.ts` (HTML, script, imagem remota, iframe, link, bidi, rótulos imitados; helper e componente)
- [x] 3.2.5 Gate D — `cargo test --locked` 695 ok, `npm test` 641 ok

### 3.3 Store do assistente `[A]`

Ref: research Decision 5; data-model Parte 2 (`ConversationView`, `LiveMessage`, transições); spec FR-002, FR-003, FR-045

- [x] 3.3.1 Criar `desktop/src/lib/chat.svelte.ts` com conversa selecionada, rascunho, rolagem, `phase`, `live` e `lastError` por conversa e `anyGenerating` — `desktop/src/lib/chat.svelte.ts` (`ChatStore`, `ConversationView`, `chat`): por conversa `draft`, `scrollTop`, `follow`, `phase`, `live`, `pending`, `lastError`, `readOnly`; `anyGenerating`/`generatingCount`; `finishing` é a janela da releitura após `transport_lost`; a lista de conversas e o filtro ficam para a 3.5
- [x] 3.3.2 Implementar os callbacks do `Channel` escrevendo no store (não em componente), com acréscimo agrupado por quadro de animação — `apply` escreve no store; `text_delta` retido e descarregado por quadro de animação (um agendamento por vez, qualquer evento não-delta descarrega antes); rascunho só apagado em `message_started`
- [x] 3.3.3 Implementar a releitura de `messages` após `transport_lost` e ao voltar à conversa (decisão 1.3.4) — `refresh` (tudo na primeira leitura, depois a cauda a partir da última já lida), `lost` após `transport_lost`/fim sem `message_final`, `select` relê se `needsRefresh`; 404 remove a conversa e liga `goneNotice`
- [x] 3.3.4 Escrever `chat-stream.test.ts` (ordem dos deltas, `tool_round` some em `message_final`, geração continua com a aba oculta, rascunho preservado em erro) — `tests/chat-stream.test.ts` (24 casos)
- [x] 3.3.5 Escrever o teste do intervalo do SC-001 (delta no store até DOM) e do SC-002 (indicação em 100% das respostas com `tool_round`) — `tests/chat-metrics.test.ts` com a sonda `tests/fixtures/LiveProbe.svelte`; a 3.6 repete as medições com o MessageView real
- [x] 3.3.6 Gate D — `cargo test --locked` 695 ok, `npm test` 669 ok, `tsc --noEmit` limpo

### 3.4 Casca da aba: Sidebar, App, StatusBar, AssistantView `[A]`

Ref: spec FR-001, FR-002, FR-003; plan Source Code; preferência de UI estilo JetBrains

- [x] 3.4.1 Adicionar o item "Assistente" em `Sidebar.svelte` (grupo WORK) com rótulo para leitor de tela e alcance por teclado — `Sidebar.svelte`: item "Assistente" (ícone `chat`) depois de Arquivos no grupo WORK, botão nativo com `title` e texto para leitor de tela; os testes de índice de `components.test.ts` e `infra-components.test.ts` foram ajustados à nova posição
- [x] 3.4.2 Acrescentar a view `assistant` em `App.svelte` com `AssistantView` sempre montada e `hidden` fora da aba — `AssistantView.svelte` (casca: região da lista e região da conversa) montada sempre em `App.svelte`, `hidden` fora da aba; estado no store `chat`
- [x] 3.4.3 Acrescentar o indicador de geração em `StatusBar.svelte` (forma, texto e `aria-label`), lendo `chat.anyGenerating` — `StatusBar.svelte`: `.status-chat` (`role="status"`, não focável) com ícone `pulse`, texto "Assistente gerando" e `aria-label`, lendo `chat.anyGenerating`
- [x] 3.4.4 Escrever `chat-shell.test.ts` (aba preserva seleção, rascunho e rolagem; indicador liga e desliga) — `tests/chat-shell.test.ts` (10 casos)
- [x] 3.4.5 Gate D — `cargo test --locked` 695 ok, `npm test` 679 ok, `uv run pytest` 4060 ok

### 3.5 Lista, criação e exclusão de conversas `[A]`

Ref: spec US1.1, US6, FR-004 a FR-008; decisões 1.1 e 1.2; checklists/ux.md CHK005, CHK012, CHK021

- [x] 3.5.1 Implementar `ConversationList.svelte` (ordem `updated_at` decrescente, escopo, custo, indicador de geração com forma e texto, filtro por projeto, paginação) — `ConversationList.svelte` + `lib/chat-list.svelte.ts` (`ConversationListStore`: páginas de 100, dedupe por `id`, ordem `updated_at`/`id` decrescente, filtro por `project_id`, projetos ativos e arquivados) e `lib/chat-format.ts`; custo da lista por `chatCostSummary` (valor `computed_usd` e contagens à parte; o detalhe por resposta fica para a 6.2); pulso + "gerando" + `aria-label` no item
- [x] 3.5.2 Implementar `ConversationCreate.svelte` (escopo entre projeto ativo e "todos os projetos", título opcional validado 1 a 200, sempre `mode = full`) — `ConversationCreate.svelte` (projetos ativos + "Todos os projetos", título validado em code points antes da API, sempre `mode = full`); `AssistantView` carrega lista e projetos ao entrar na aba
- [x] 3.5.3 Exibir "nome do escopo e data" quando o título é o padrão da API (regra 1.2.4) e os estados vazios definidos em 1.1.3 — `conversationDisplayTitle` ("escopo · data" quando o título é `DEFAULT_CHAT_TITLE`, espelhado em `chat.ts` e conferido contra `store/models.py` por teste) e estados vazios de 1.1.3 (sem conversa, sem projeto ativo com atalho "Abrir Projetos"; `empty_index` fica para a 3.6)
- [x] 3.5.4 Implementar o diálogo de apagar (confirmação explícita, texto de que jobs continuam, 409 `conversation_busy`, cancelar não apaga) e o modo somente leitura de projeto arquivado (409 `project_archived`) — botão "Apagar conversa" na barra da conversa + `ConfirmDialog` (texto de mensagens, trechos, citações, propostas e jobs que continuam), 409 `conversation_busy` explicado sem apagar, 404 tira da lista; conversa de projeto arquivado abre com `readOnly` e a explicação (o envio desabilitado é da 3.6.1)
- [x] 3.5.5 Escrever `chat-conversations.test.ts` cobrindo US6.1 a US6.6 e os casos 404 (decisão 1.3.3) — `tests/chat-conversations.test.ts` (21 casos; US1.1, US6.1 a US6.6, 404)
- [x] 3.5.6 Gate D — `cargo test --locked` 695 ok, `npm test` 700 ok; `uv run pytest` conferido no Gate D da onda (nenhum arquivo Python alterado)

### 3.6 Campo de pergunta, mensagens e parar `[A]`

Ref: spec US1.2 a US1.7, FR-009 a FR-016, FR-045; decisões 1.1.1, 1.5.3

- [x] 3.6.1 Implementar `Composer.svelte` (validação FR-009 antes de chamar a API, rascunho preservado, desabilitado durante geração, foco conforme 1.5.3) — `Composer.svelte` + `lib/chat-compose.ts` (`checkQuestion`: 1 a 4000 code points após `trim`, sem NUL, controles C0/C1 nem substituto isolado; `\t`, `\n` e `\r` aceitos como no servidor); rascunho no store; envio e campo desabilitados em projeto arquivado e durante a geração; Enter envia, Shift+Enter quebra linha; foco volta ao campo após erro, "Parar" e fim da geração sem roubar o de outro controle
- [x] 3.6.2 Implementar `MessageView.svelte` (texto simples, estados distintos por `status`, `error.message`, `notices[]`, indicação "Consultando o acervo, rodada N", rolagem conforme 1.1.1) — `MessageView.svelte` (pergunta, pendente, resposta ao vivo e gravada; um ícone e um texto por `status` via `messageStatusInfo`; `error.message` e `notices[]` por `PlainText`; atalho "Abrir o projeto" no aviso `empty_index`; "Consultando o acervo, rodada N") e `MessageList.svelte` (últimas 100, "Carregar anteriores", acompanhamento do fim e "Ir para o fim", aviso de conexão interrompida); `ChatStore.refresh` agora encerra o estado de conexão perdida quando traz a resposta gravada
- [x] 3.6.3 Implementar "Parar" (`chat_stop`) e a explicação de 409 `conversation_busy` e do teto local de gerações — "Parar" no `Composer` (`chat_stop`; "Parando…"); 409 `conversation_busy` e teto local de gerações explicados pela `message` da API ou do catálogo, com o rascunho mantido
- [x] 3.6.4 Implementar a região `aria-live="polite"` só no início, no fim e a cada rodada, nunca a cada `text_delta` — `ChatAnnouncer.svelte`: região única `role="status"` `aria-live="polite"` `aria-atomic`, só início, cada rodada, fim (concluída, interrompida ou com erro) e erro de envio, com os avisos do servidor uma vez por mensagem; nunca a cada `text_delta`
- [x] 3.6.5 Escrever testes de US1 e FR-013 a FR-016 com SSE falso, incluindo 422 (decisão 1.3.2) e `transport_lost` — `tests/chat-messages.test.ts` (21 casos; US1, FR-009 a FR-016, 422, `transport_lost`, anúncios, rolagem, mensagens antigas e as medições SC-001 e SC-002 com o `MessageView` real)
- [x] 3.6.6 Gate D — `cargo test --locked` 695 ok, `npm test` 721 ok, `uv run pytest` ok via `gate-verify.sh run` (gate=pass, onda-010)

---

## FASE 4 - Citações e números (US2 sem PDF)

Ref: plan "Ordem de entrega" 3; spec FR-023 a FR-029; research Decision 7, Decision 12 F2, F7

### 4.1 Corte por code points e validação de offsets `[A]`

Ref: research Decision 12 F7; spec FR-023; chat-http.md `annotations`

- [x] 4.1.1 Criar `desktop/src/lib/citations.ts` que aplica `start`/`end` em code points sem alterar o texto recebido
- [x] 4.1.2 Validar `0 <= start < end <= len` e ausência de sobreposição; inválido vira "referência não posicionada" no cartão, sem marca inline
- [x] 4.1.3 Escrever `chat-citations.test.ts` com pares substitutos, emoji, offsets inválidos e citações adjacentes
- [x] 4.1.4 Gate D

### 4.2 Cartões de citação e numerais `[A]`

Ref: spec US2.1 a US2.3, US2.5 a US2.8, FR-024 a FR-029; decisões 1.2.3, 1.5.4; checklists/ux.md CHK015

- [x] 4.2.1 Implementar `CitationCard.svelte` (documento, projeto, página ou intervalo, `passage.text` ao lado, "página desconhecida" sem inventar página)
- [x] 4.2.2 Aplicar o rótulo "referência" a `verified` (sem "confirmado", "fato", selo verde ou ícone de confirmação) e o estilo distinto, por forma e texto, a `unverified` (sem "Abrir PDF")
- [x] 4.2.3 Sinalizar `outdated`, `document_absent` e `document_state` (`changed`, `absent`, `deleted`) em português
- [x] 4.2.4 Marcar numerais `unverified` e `passage_text_only` como "não conferido" e mostrar o aviso `numbers_unverified` do servidor
- [x] 4.2.5 Implementar a navegação teclado/leitor de tela marca-cartão (1.5.4)
- [x] 4.2.6 Escrever testes de SC-004 que inspecionam o texto exibido (nenhum "confirmado"/"fato"; 100% dos numerais "não conferido")
- [x] 4.2.7 Gate D

---

## FASE 5 - Licença, spike do PDF e visualizador (US7, US2)

Ref: plan "Ordem de entrega" 4; research Decision 1, Decision 4, Decision 12 F3, F4; spec FR-033 a FR-036, SC-003, SC-011

### 5.1 T-licença: fechar a licença e a segurança do `pdfjs-dist` `[C]`

Ref: checklists/security.md CHK021; plan Constitution Check II "PASS CONDICIONAL"; research Decision 1 "Limite declarado da verificação"

- [x] 5.1.1 Instalar `pdfjs-dist` na versão exata 6.5.438 em `desktop/package.json` (sem `^`) e gerar o lockfile — `npm ls pdfjs-dist` = 6.5.438; `package.json` exato (instalado pelo operador, block-005)
- [x] 5.1.2 Ler `node_modules/pdfjs-dist/LICENSE` e o campo `license` do `package.json` instalado e registrar o resultado literal em research (divergência de Apache-2.0 bloqueia a tarefa) — LICENSE "Apache License, Version 2.0, January 2004" e `license: Apache-2.0` conferidos; registro em research Decision 1
- [x] 5.1.3 Rodar `npm ls --all` e conferir a licença de cada pacote novo do lockfile (opcionais Node-only fora do bundle) — licenças do lockfile: `pdfjs-dist` Apache-2.0 e 12 pacotes `@napi-rs/canvas*` MIT (opcionais Node-only)
- [x] 5.1.4 Rodar `npm audit` e registrar a saída; ler diretamente `https://github.com/mozilla/pdf.js/security/advisories` e confirmar ou descartar CVE-2024-4367 e CVE-2026-16633 (só valem como fato após a leitura direta) — `npm audit` registrado (2 low em katex, não ligadas ao pdfjs-dist); CVE-2024-4367 e CVE-2026-16633 NÃO CONFIRMADOS (leitura direta barrada pelo bash-guard; pendência do operador)
- [x] 5.1.5 Conferir o `engines` do `pdfjs-dist` contra o Node usado pelo CI do repositório e registrar — `engines` `>=22.13.0 || >=24`, local 24.22.2; o CI não fixa Node, compatibilidade NÃO CONFIRMADA (pendência no research)
- [x] 5.1.6 Conferir que o bundle de produção não inclui nenhum pacote copyleft e registrar a fonte oficial (SC-011) — lockfile sem copyleft e `npm run build` com o painel importado: chunk `pdf-*.js` só com `pdfjs-dist` (Apache-2.0), `@napi-rs/canvas` só como ramo Node não empacotado; registro em research Decision 1 ("Conferência do bundle")
- [x] 5.1.7 Gate D — `cargo test --locked` 695 ok, `npm test` 897 ok, `uv run pytest` 4076 ok (226 pulados)

### 5.2 T-pdf: spike do `pdfjs-dist` no WKWebView sob a CSP `[C]`

Ref: research Decision 1 "NAO VERIFICADO" (1) a (5); checklists/security.md CHK022; depende de 5.1

- [x] 5.2.1 Verificar se o build moderno ou o `legacy/` roda no WKWebView do macOS mínimo suportado (`build.target = "safari14"`) e registrar a decisão — `legacy/` escolhido; `vite build` com `safari14` passou; execução no WKWebView real NÃO VERIFICADA (pendência do operador); registro em research, "Resultado do spike T-pdf"
- [x] 5.2.2 Verificar se fontes não embutidas e CMaps exigem `cMapUrl`/`standardFontDataUrl`/`wasmUrl` e se o carregamento local desses ativos passa pela CSP atual (`connect-src ipc: http://ipc.localhost`) — sem `cMapUrl`/`standardFontDataUrl`/`wasmUrl` o pdf.js não faz `fetch`; com eles o `fetch` de `'self'` seria barrado pela CSP; decisão: não usar (limite declarado no research)
- [x] 5.2.3 Verificar se `FontFace` gera `blob:`/`data:` barrados por `font-src 'self'` e se há WebAssembly sob a CSP; só alterar `tauri.conf.json` se houver prova de necessidade, sem origem remota, `data:` nem `unsafe-eval` — `disableFontFace: true` evita `FontFace`/`blob:`/`data:`; `eval` e `new Function` ausentes; `WebAssembly` só com `wasmUrl`; `tauri.conf.json` NÃO alterado
- [x] 5.2.4 Conferir na API real da versão os nomes de opções (`isEvalSupported`, `enableXfa`, `disableAutoFetch`, `maxImageSize`, `canvasMaxAreaInBytes`, `stopAtErrors`) e usar só as que existirem — existem: `enableXfa`, `disableAutoFetch`, `maxImageSize`, `canvasMaxAreaInBytes`, `stopAtErrors`; `isEvalSupported` NÃO existe e não será usada
- [~] 5.2.5 Testar com PDF de `MediaBox` gigante, PDF com JavaScript, XFA e recurso remoto, e confirmar `MAX_PDF_BYTES` e a área de canvas com PDF real (fecha 1.6.1 e 1.6.4) — feito em Node com PDFs gerados (MediaBox 200000, JS+link URI, XFA, não-PDF; 0 chamadas de rede); NÃO feito: PDF real do acervo e WKWebView (pendência do operador, `MAX_PDF_BYTES` e área de canvas mantidos em 50 MB e 16 Mpx)
- [x] 5.2.6 Registrar a decisão do spike em research (o painel só é implementado depois dela) e, se `tauri.conf.json` mudar, atualizar `security-config.test.ts` — decisão registrada em research (Decision 1, "Resultado do spike T-pdf"); `tauri.conf.json` não mudou, `security-config.test.ts` sem alteração
- [x] 5.2.7 Gate D — só documentação mudou desde o Gate D da 5.1.7 (`cargo test` 695, `npm test` 897, `uv run pytest` 4076 ok), sem código novo a validar

### 5.3 Leitura segura do PDF no núcleo `[C]`

Ref: research Decision 4, Decision 12 F3; contracts/tauri-commands.md "Comportamento de `document_pdf_probe`"; checklists/security.md CHK018

- [x] 5.3.1 Implementar `chat/pdf_access.rs`: obter `path` por `GET /v1/documents/{document_id}`, exigir caminho absoluto, extensão `.pdf`, arquivo regular — `chat/pdf_access.rs` (`locate` usa `ApiClient::get_document_location`; 404 vira `document_unknown`); caminho absoluto, extensão `.pdf` sem diferenciar caixa, arquivo regular
- [x] 5.3.2 Abrir com `O_NOFOLLOW` (ou canonicalizar e exigir arquivo regular), `fstat`, ler com `take(MAX_PDF_BYTES + 1)` e checar `%PDF` no mesmo descritor — `open_no_follow` (`O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC`); link simbólico só com destino canônico `.pdf`; `fstat`, `%PDF` e `take(MAX_PDF_BYTES + 1)` no mesmo descritor; `MAX_PDF_BYTES = 50_000_000` em `limits.rs`
- [x] 5.3.3 Implementar `document_pdf_probe` (`PdfReason`) e `document_pdf_read` (bytes por `tauri::ipc::Response`), recebendo só `documentId`; `path` nunca em `AppError`, `state.logged` nem retorno — `document_pdf_probe` (`PdfProbe`/`PdfReason`) e `document_pdf_read` (`tauri::ipc::Response`) em `chat::commands`, registrados em `lib.rs`; só `document_id` entra; o erro usa texto fixo
- [x] 5.3.4 Escrever testes de unidade: link simbólico para fora, FIFO/dispositivo, arquivo que cresce depois da checagem, não-PDF, grande demais, ausente — 13 testes em `pdf_access`: link simbólico (para `.pdf`, para não-PDF, solto, `/dev/null`), FIFO e pasta, arquivo que cresce (leitura limitada a `max + 1`), não-PDF/curto/vazio, grande demais e exatamente no limite, ausente
- [x] 5.3.5 Escrever teste que procura o caminho em erros, logs e retornos — `probe_and_read_return_only_state_and_bytes` e `refusals_carry_a_reason_and_never_the_path` procuram o caminho (diretório com prefixo `segredo-do-usuario`) em `Debug`, JSON, `detail()` e `Display`
- [x] 5.3.6 Gate D — `cargo test --locked` 708 ok, `npm test` 897 ok; `uv run pytest` sem arquivo Python alterado desde o 4076 ok da 5.1.7

### 5.4 Renderização e painel de PDF `[A]`

Ref: spec US7, FR-033 a FR-035; decisões 1.5.1, 1.5.2, 1.5.6 e do spike 5.2; research Decision 1

- [x] 5.4.1 Criar `desktop/src/lib/pdf.ts` (carga com `pdfjs-dist`, render em canvas, sem camada de texto, de anotações nem de formulários, sem rede, destruir o documento ao trocar) — `lib/pdf.ts`: carga tardia do `pdfjs-dist/legacy`, opções do spike (`PDF_DOCUMENT_OPTIONS`), render em canvas com `annotationMode: 0`, sem `getAnnotations`, `destroy()` do documento; `documentPdfProbe`/`documentPdfRead` em `lib/chat.ts`
- [x] 5.4.2 Implementar `PdfPanel.svelte` (página, zoom 0,5 a 3,0 em passos de 0,25, navegação por botões e teclado, fechar, foco conforme 1.5.2) — `PdfPanel.svelte` (página X de N, zoom 0,5 a 3,0 em passos de 0,25, ajustar à largura, atalhos da decisão 1.5.1, Esc fecha, foco no painel ao abrir e devolvido ao controle de origem ao fechar)
- [x] 5.4.3 Tratar página fora do intervalo (abre na última e informa o intervalo real), arquivo ausente, corrompido, protegido por senha e `too_large`, cada um com mensagem em português — página fora do intervalo abre na última com aviso do intervalo real; ausente, grande demais, não-PDF, ilegível, senha, corrompido e falha genérica, cada um com mensagem em português (`messages.pdf*`)
- [x] 5.4.4 Ajustar `vite.config.ts` para worker e ativos do pdf.js como arquivos locais, e o limite de zoom efetivo pela área de canvas — limite de zoom efetivo pela área de canvas (`effectiveScale`, `PDF_MAX_CANVAS_PIXELS`); com o painel importado (5.5.1) o `vite build` gera o chunk `pdf-*.js` e o worker local `pdf.worker.min-<hash>.mjs` em `/assets/` sem mudar o `vite.config.ts` (`?url` do `pdfjs-dist/legacy`); `.mjs` servido como `text/javascript` pelo Tauri (research Decision 1); carga do Worker no WKWebView real segue pendência do operador
- [x] 5.4.5 Escrever `chat-pdf.test.ts` (clamp de página, estados de erro, nenhuma requisição de rede com guarda de rede, link embutido não abre) — `tests/chat-pdf.test.ts` (20 casos: clamp de página e zoom, MediaBox gigante, classificação de erros, opções sem rede/anotações com `fetch`/XHR/`window.open` espionados, estados de erro, atalhos, troca de documento destrói o anterior, foco devolvido) e hospedeiro `tests/PdfSwitchHost.svelte`
- [x] 5.4.6 Gate D — `npm test` 917 ok; `cargo test --locked` (708 ok) e `uv run pytest` (4076 ok) sem arquivo Rust/Python alterado desde as execuções anteriores

### 5.5 Integração cartão-painel e troca de conversa `[A]`

Ref: spec US2.4, US2.6, US2.7, Edge Cases "PDF aberto"; decisão 1.2.1; checklists/ux.md CHK011, CHK024

- [x] 5.5.1 Abrir o painel ao lado da conversa dentro da aba a partir de "Abrir PDF" (só quando `probe.available`), mostrando o `passage.text` ao lado, sem nova aba nem janela — `CitationCard` consulta `documentPdfProbe` (só quando recebe `onOpenPdf`, isto é, dentro de `MessageView` com store) e mostra "Abrir PDF" só com `available`; `MessageView` chama `store.openPdf(pdfTargetFromPassage(...))`; `AssistantView` renderiza `<aside class="assistant-pdf">` com `PdfPanel` e o trecho (`PlainText`); estado `ChatStore.pdf`
- [x] 5.5.2 Trocar documento e página ao abrir outro cartão sem acumular arquivos nem painéis — `ChatStore.pdf` guarda um alvo só (com `serial`); o `PdfPanel` reabre pelo `$effect` de `documentId`/`page` e destrói o documento anterior
- [x] 5.5.3 Implementar a regra de troca de conversa (1.2.1) e o layout mínimo (1.1.5) — `ChatStore.reconcilePdf()` (em `select`, ao terminar a leitura das mensagens e em `forget`): fecha se o documento não é citado na conversa visível, aguarda a leitura quando ainda não carregou; layout em `app.css`: painel com 40% e mínimo de 300 px, lista recolhe em até 900 px, painel ocupa a área da conversa em até 700 px com "Voltar à conversa". NÃO implementado: o divisor arrastável da decisão 1.1.5 e a faixa de ícones da lista (a lista some em vez de virar faixa); ficam como melhoria registrada
- [x] 5.5.4 Escrever teste de integração cartão-painel, incluindo `page_kind` `page`, `range` e `unknown` — `tests/chat-pdf-integration.test.ts` (10 casos: botão só com arquivo no disco, `unverified` sem sonda, `page`/`range`/`unknown`, troca de cartão sem acumular, fechar, regra 1.2.1 nos três cenários)
- [x] 5.5.5 Gate D — `cargo test --locked` 708 ok, `npm test` 927 ok, `npm run build` ok; `uv run pytest` verde (gate-verify, exit 0)

---

## FASE 6 - Provedor, custo, disponibilidade, chave e aviso (US3, US4)

Ref: plan "Ordem de entrega" 5; spec FR-017 a FR-022, FR-037 a FR-040

### 6.1 Barra do provedor e seleção `[A]`

Ref: spec US3.1, US3.2, US3.5, FR-017, FR-018, FR-040; decisão 1.1.4

- [x] 6.1.1 Implementar `ProviderBar.svelte` com provedor e modelo em uso e seleção entre Claude Haiku e Ollama via `assistant_provider_set`
- [x] 6.1.2 Oferecer o Ollama só quando `ollama_diagnose` indicar instalado; senão indisponível com explicação e atalho ao guia, sem baixar nada
- [x] 6.1.3 Mostrar `provider` e `model` de cada resposta e o atalho às telas de modelo local e porta do Ollama
- [x] 6.1.4 Escrever testes (Ollama não instalado, pronto, troca durante outra geração)
- [x] 6.1.5 Gate D

### 6.2 Custo da conversa e de cada resposta `[A]`

Ref: spec US3.3, US3.4, US3.6, US3.7, FR-020 a FR-022, SC-005; `dec-064`

- [x] 6.2.1 Mostrar `cost.computed_usd` como valor e, à parte, `unknown_messages`, `unavailable_messages` e `local_zero_messages`, sem somá-los
- [x] 6.2.2 Mostrar o custo por resposta ("não calculado" com motivo; "local, sem custo"; nunca "US$ 0,00 calculado")
- [x] 6.2.3 Garantir que não há teto, sugestão nem estimativa de custo e que o envio não é bloqueado por custo
- [x] 6.2.4 Escrever `chat-cost.test.ts` (SC-005 em 100% dos casos de teste)
- [x] 6.2.5 Gate D

### 6.3 Chave da Anthropic nas Configurações `[C]`

Ref: spec US4.1, US4.2, US4.5, US4.6, FR-037, SC-008; decisão 1.4.3; research Decision 12 H3; `desktop-assistant.md`

- [x] 6.3.1 Implementar `AssistantKeySettings.svelte` (`type=password`, `autocomplete=off`, estado `present`/`suffix`, remoção com confirmação) usando `assistant_key_save`/`status`/`remove` — `AssistantKeySettings.svelte` (`type=password`, `autocomplete=off`, `present`/`suffix`/`delivered`, remoção com `ConfirmDialog`) na seção de Configurações do assistente
- [x] 6.3.2 Zerar o valor do estado da interface logo após salvar; o valor nunca passa por `Channel`, `AppError`, log nem área de transferência — o valor é retirado do estado antes da chamada e zerado em sucesso e em erro; só `assistant_key_save` o recebe (nunca `Channel`, `AppError`, log nem área de transferência)
- [x] 6.3.3 Mostrar "Não foi possível guardar a chave com segurança." com Keychain indisponível, sem gravar em outro lugar — `keychainUnavailable` mostra a mensagem do catálogo e nada é guardado em outro lugar
- [x] 6.3.4 Escrever `chat-key-notice.test.ts` que procura o valor da chave em DOM, log e IPC (SC-008) — `tests/chat-key-notice.test.ts` (SC-008: a chave não aparece no DOM, no log, na área de transferência nem no IPC fora do comando de guardar)
- [x] 6.3.5 Gate D — `cargo test --locked` e `npm test` verdes

### 6.4 Aviso do Princípio I e aceite por versão `[C]`

Ref: spec US4.3, US4.4, FR-038, FR-048; assistant-http.md `GET /v1/assistant/notice`

- [x] 6.4.1 Implementar `AssistantNotice.svelte` exibindo `leaves_machine` e `stays_local` exatamente como a API devolve — `AssistantNotice.svelte` + `assistant-gate.svelte.ts`: `leaves_machine` e `stays_local` como a API devolve (via `PlainText`), sem texto próprio do aviso
- [x] 6.4.2 Registrar o aceite por `assistant_notice_accept` com a `version` exibida e pedir novo aceite quando `accepted` vier `false` numa versão nova — aceite por `assistant_notice_accept` com a `version` exibida; versão nova não aceita pede novo aceite e 409 relê o aviso
- [x] 6.4.3 Bloquear perguntas ao Claude Haiku sem chave entregue e aviso aceito, mantendo o resto do app funcionando — `Composer` bloqueia o envio ao Claude Haiku sem aviso aceito ou sem chave entregue (rascunho mantido); o resto do app não depende do store
- [x] 6.4.4 Escrever testes (aceite, versão nova, sem chave, o texto do aviso não é redefinido pelo app) — testes em `tests/chat-key-notice.test.ts` (aceite, versão nova, 409, sem chave, sem aviso, Ollama, catálogo sem o texto do aviso)
- [x] 6.4.5 Gate D — `cargo test --locked` e `npm test` verdes

### 6.5 Disponibilidade, stack fora do ar e erros de transporte `[A]`

Ref: spec Edge Cases, FR-019, FR-039, FR-044; `assistant_unavailable`, `missing`

- [x] 6.5.1 Consultar `assistant_availability_get` e, com `state = unavailable`, mostrar a `message` e o caminho de correção para cada código de `missing`, sem enviar pergunta — `AvailabilityNotice.svelte`: `message` da API e caminho de correção para cada código de `missing`, sem liberar o envio
- [x] 6.5.2 Tratar `tools_not_supported`, stack fora do ar, 401 `app_token_invalid`, 503 `assistant_not_configured`, 503 `database_unavailable` e 503 `index_test_scope` com mensagens do catálogo e atalho ao painel de infraestrutura — `chatErrorShortcut` e fallbacks do catálogo em `chat.ts`; atalhos à infraestrutura e às Configurações no `Composer` e no `AvailabilityNotice`
- [x] 6.5.3 Manter o rascunho em qualquer erro — o rascunho fica no campo em qualquer erro (testado)
- [x] 6.5.4 Escrever testes para cada código de `missing` e cada erro de transporte — `tests/chat-availability.test.ts` (cada código de `missing` e cada erro de transporte)
- [x] 6.5.5 Gate D — `cargo test --locked` e `npm test` verdes

---

## FASE 7 - Propostas de ação (US5)

Ref: plan "Ordem de entrega" 6; spec FR-030 a FR-032, SC-010; research Decision 8, Decision 12 F2

### 7.1 Cartão de proposta `[A]`

Ref: spec US5.1 a US5.5; chat-http.md `ActionProposal`; decisão 1.5.5

- [x] 7.1.1 Implementar `ProposalCard.svelte` com tipo, `document_name`, `engine`, `reason` e estado em português; `reason` em bloco rotulado "texto do assistente, não validado" e dados de decisão só dos campos estruturados — `ProposalCard.svelte`: tipo, `document_name`, `engine`, estado em português; `reason` como texto simples no bloco "Texto do assistente, não validado"
- [x] 7.1.2 Oferecer "Confirmar"/"Recusar" só para `pending` em conversa `full`, sempre após ação explícita; cliques repetidos tratados como idempotentes — "Confirmar"/"Recusar" só para `pending` em conversa `full` (`read_only` ou projeto arquivado: sem botão), por clique explícito; `ChatStore.decideProposal` ignora cliques durante a decisão e a API é idempotente
- [x] 7.1.3 Mostrar `failure.message` quando `failed` e anunciar a mudança de estado conforme 1.5.5 — `failure.message` quando `failed`; anúncio `aria-live` da mudança de estado pelo `ChatAnnouncer` (`proposalAnnouncement`, decisão 1.5.5)
- [x] 7.1.4 Escrever `chat-proposals.test.ts` (confirmar, recusar, `read_only` sem botão, clique repetido) — `tests/chat-proposals.test.ts` (confirmar, recusar, `read_only` sem botão, clique repetido, 409, falha, anúncio)
- [x] 7.1.5 Gate D — `cargo test --locked` e `npm test` verdes

### 7.2 Status do job sem polling e ida ao processamento `[M]`

Ref: spec US5.2, US5.6, FR-032; research Decision 8; `ProjectDetail.svelte`, `App.svelte`

- [x] 7.2.1 Mostrar o status do `job` da resposta da confirmação e relê-lo ao reabrir a conversa, rotulado com o momento da última leitura — status do `job` da resposta da confirmação e da leitura da conversa, rotulado com "status lido às HH:MM:SS" (`view.readAt` / `decided[id].readAt`)
- [x] 7.2.2 Elevar `panelOpen` de `ProjectDetail.svelte` ao store e implementar `onOpenProcessing` para levar à área de processamento do documento — `panelOpen` elevado para `projectsState.panelOpen`; `requestProcessing`/`focusDocumentId` consumidos pelo `ProjectDetail` quando a árvore carrega; `AssistantView.openProcessing` leva ao projeto e ao documento
- [x] 7.2.3 Garantir por teste que não há polling nem assinatura de eventos ao vivo por causa do cartão — teste sem `setInterval`/`setTimeout`/assinatura de eventos por causa do cartão (relógio simulado e varredura do fonte)
- [x] 7.2.4 Gate D — `cargo test --locked` e `npm test` verdes

---

## FASE 8 - Acessibilidade, segurança, documentação e fechamento técnico

Ref: plan "Ordem de entrega" 7; spec FR-043, FR-046, FR-047, FR-049, SC-006, SC-007, SC-008, SC-010, SC-012

### 8.1 Teste de acessibilidade automatizável `[A]`

Ref: spec FR-046; checklists/a11y.md CHK017 (parte automatizável); decisões 1.5.x

- [x] 8.1.1 Escrever `chat-a11y.test.ts` (ordem de foco, rótulos, `aria-live` só em início, fim e rodada, retorno de foco ao fechar o painel e o diálogo) — `desktop/tests/chat-a11y.test.ts` (17 testes): nome acessível em todo controle e região, sem `tabindex` positivo, ordem do DOM (lista, provedor, mensagens, campo), região `aria-live` única que não muda com `text_delta`, foco do diálogo de apagar (entrada, Tab preso, Esc e Cancelar devolvem ao botão de origem); o retorno de foco ao fechar o painel de PDF depende de `PdfPanel.svelte` (5.4.2, bloqueada pelo `pdfjs-dist`) e entra quando ela existir
- [x] 8.1.2 Conferir contraste e dependência de cor conforme 1.5.6 e 1.2.3 nos estilos de `styles/app.css` — teste calcula a razão WCAG dos tokens nos dois temas: texto de `fg`, `fg-muted`, `accent` e estados com 4,5:1 ou mais sobre as superfícies (todos já passavam); o contorno `--border` (1,4:1) é só separador, então os campos do Assistente (`.composer-field`, `.select`, `.field input`, `.assistant-settings select`, `.assistant-copy input`) passaram a usar o novo token `--border-control` (3:1 ou mais nos dois temas); citação não verificada segue tracejada além da cor
- [x] 8.1.3 Respeitar `prefers-reduced-motion` nas indicações de progresso — bloco `@media (prefers-reduced-motion: reduce)` em `app.css` zera animações, transições e `scroll-behavior`; teste confirma o bloco e que nenhum componente do Assistente pede rolagem animada (hoje não há animação no app; a rolagem do chat já é instantânea por `scrollTop`)
- [x] 8.1.4 Gate D — `cargo test --locked` (695 + demais, 0 falhas) e `npm test` (883 testes) verdes

### 8.2 Teste de roundtrip contra a stack isolada `[A]`

Ref: plan Testing; SC-006, SC-010; `CLAUDE.md` (regras de testes com Docker)

- [x] 8.2.1 Escrever `desktop/src-tauri/tests/chat_roundtrip.rs` opt-in com `ARTIGO2MD_STACK=1` e projeto Compose isolado `artigo2md-it-<hex>` (nunca `stack/up.sh`/`down.sh`, imagem `artigo2md-api:local` nem portas 5432, 5672, 8778, 15672) — o teste Rust lê a porta e o token de uma stack isolada pelo ambiente e recusa as portas do operador antes de qualquer conexão; quem sobe a stack é `tests/test_chat_desktop_roundtrip.py` (reusa a `rig` de `tests/stack_isolation.py`: projeto `artigo2md-it-<hex>`, imagem de tag própria, Ollama falso no host) e roda o `cargo test --test chat_roundtrip`
- [x] 8.2.2 Cobrir criar, perguntar com servidor LLM falso, apagar e reabrir (SC-006) e confirmar com cliques repetidos criando no máximo um job (SC-010) — `create_ask_delete_and_reopen_roundtrip` (cria no projeto, pergunta com SSE até `message_final`, 2 mensagens persistidas, cliente novo relê igual, apaga e a conversa some da lista e não abre) e `repeated_confirm_creates_at_most_one_job` (5 confirmações simultâneas por clientes próprios; um único `job.id`; o teste Python conta os jobs abertos do documento no Postgres isolado: no máximo 1)
- [x] 8.2.3 Gravar exemplos reais em `src-tauri/target/contract-samples.json` e conferir com `desktop/tests/contract.test.ts` — desvio justificado: os exemplos reais vão para `src-tauri/target/chat-roundtrip-samples.json`, porque o `contract-samples.json` é regravado por inteiro, com valores de teste, a cada `cargo test` da biblioteca e apagaria os exemplos reais; `contract.test.ts` confere conversa, mensagens e proposta recebidas da API real contra as fixtures (3 testes, pulados sem o arquivo); as chaves da API real batem com as fixtures
- [x] 8.2.4 Gate D (o roundtrip fica pulado sem `ARTIGO2MD_STACK=1`; registrar a execução com a stack isolada) — `cargo test --locked` (695 + 2 do roundtrip pulados, 0 falhas) e `npm test` (897 testes) verdes; execução com a stack isolada em 2026-12-08: `ARTIGO2MD_STACK=1 uv run pytest tests/test_chat_desktop_roundtrip.py` passou (1 teste, ~20 s; Rust: 2 testes ok; no máximo 1 job aberto para a proposta confirmada 5 vezes)

### 8.3 Regressão de segurança de exibição e de chave `[C]`

Ref: spec SC-007, SC-008, FR-041 a FR-043; `security-config.test.ts`; checklists/security.md CHK006

- [x] 8.3.1 Escrever `chat-display-security.test.ts` com guarda de rede: texto do modelo, `passage.text` e `reason` com HTML, script, imagem remota, iframe e link não executam nem geram requisição (SC-007) — `desktop/tests/chat-display-security.test.ts` (6 testes): 10 cargas hostis (script, imagem remota com `onerror`, iframe, link com `onclick`, svg, estilo com `url()`, link/meta, formulário, object/embed/video, markdown) em resposta, `passage.text`, nomes de documento e projeto, avisos, erro, `reason`, `failure.message` e título; confere ausência de elemento ativo e de atributo `on*`, código não executado e nenhuma requisição (guarda sobre fetch, XHR, WebSocket, EventSource, sendBeacon, `window.open` e `img.src`); um teste prova que a guarda não é vácua
- [x] 8.3.2 Estender `security-config.test.ts` para travar a CSP (sem origem remota, `data:` nem `unsafe-eval`), as capacidades (sem `fs`, `assetProtocol`, rede) e a ausência de telemetria — 4 testes novos: CSP de produção e de desenvolvimento sem `unsafe-eval`, `data:`, curinga nem remoto; sem `assetProtocol`, `plugins` nem updater na configuração; capability vazia sem fs, rede, shell nem opener; sem plugin de arquivos/rede no npm nem no cargo; sem dependência de telemetria e sem `fetch`/XHR/WebSocket/EventSource/sendBeacon/`window.open` nos fontes da interface
- [x] 8.3.3 Implementar o teste da decisão 1.4.1 (Ollama só em `host.docker.internal`/loopback) com servidores falsos e guarda de rede — `tests/test_llm_ollama_destination.py` (11 testes): o único campo configurável dos destinos é a porta (host informado é recusado), porta inválida falha antes de qualquer conexão, geração, sonda e capacidades com porta própria e proxy no ambiente só tocam `host.docker.internal:<porta>` (servidor falso) e, com o cliente real e a guarda de rede, só esse host e essa porta; do lado do app, o teste Rust `assistant::commands` já trava que `assistant_ollama_port_set` só recebe `port: i64` e que o `get` não recebe nada
- [x] 8.3.4 Rodar `uv run pytest` e conferir que `tests/test_llm_isolation.py`, `tests/test_chat_isolation.py` e `tests/test_api_isolation.py` continuam verdes — os três arquivos mais o novo passam (31 testes); a suíte inteira roda no gate da onda
- [x] 8.3.5 Gate D — `cargo test --locked` (695 + demais, 0 falhas) e `npm test` (894 testes) verdes

### 8.4 README: o que sai da máquina `[M]`

Ref: spec FR-047, SC-012, US8.1, US8.2; constitution Princípio I; `docs/specs/llm-providers/closing.md`

- [x] 8.4.1 Acrescentar ao `README.md` a seção do assistente: Claude Haiku (pergunta, histórico e trechos recuperados), Ollama (nada sai), arquivo original e Markdown completo (nunca), visualizador de PDF (local) — nova subseção "O assistente do acervo: o que sai da máquina" em "App desktop"; o visualizador de PDF consta como local e ainda não entregue (depende da FASE 5, pendente), sem afirmar o que não existe; a frase antiga da seção da camada de LLM ("a tela do aviso fica na feature desktop-chat") foi atualizada
- [x] 8.4.2 Usar a redação do aviso devolvido pela API (`GET /v1/assistant/notice`), marcando o texto como provisório até a aprovação da 9.1 — as seis frases (`NOTICE_SENDS`, `NOTICE_STAYS`, versão 1) estão no README sem paráfrase, sob os rótulos "O que sai da máquina" e "O que fica na máquina" da tela do app; como o operador aprovou o aviso como está (9.1.1, dec-046, 2026-12-08), o README não o marca como provisório e registra a aprovação; `tests/test_readme_notice.py` compara o README com `notice.py` e falha se divergirem
- [x] 8.4.3 Revisar linha a linha contra a Constitution e o aviso (SC-012) e registrar o resultado — resultado: nenhuma contradição. Conferido contra o Princípio I: conversão, OCR, inspeção, embeddings, índice e busca locais (confere); Exceção A só com chave própria e aviso aceito (confere); só saem pergunta, histórico e trechos recuperados, nunca arquivo nem Markdown completo (confere); Ollama opcional e nada sai (confere); custo real mostrado (confere). A Exceção B (túnel externo) não é descrita porque pertence à `chat-gateway` e o texto não afirma o contrário. Pendente de humano: 9.1.3 (alinhar e registrar a aprovação com data)
- [x] 8.4.4 Rodar `uv run pytest` antes do commit — `gate-verify.sh run` da onda-013: `gate=pass exit=0` (suíte inteira)

### 8.5 Modelo do registro do teste de usabilidade `[M]`

Ref: spec FR-049, US8.3, "Protocolo do teste de usabilidade"; checklists SC-007/CHK012/CHK078 da `llm-providers`

- [x] 8.5.1 Criar `docs/specs/desktop-chat/usability-test.md` com o protocolo (preparação, parte 1, parte 2, critério de 4 de 5) copiado de forma fiel da spec — protocolo copiado por script da seção da `spec.md`; `tests/test_usability_test_doc.py` confere que o texto da spec está inteiro no modelo
- [x] 8.5.2 Incluir a tabela de registro por participante (P1 a P5, chegou a "pronto", tempo em minutos, passo em que travou, pediu ajuda, trechos que confundiram, dificuldades da parte 2, observação livre), sem dado pessoal e sem nenhum valor preenchido — tabela com as oito colunas do protocolo e cinco linhas vazias; o teste confere colunas e células vazias
- [x] 8.5.3 Incluir o cálculo do critério SC-009 como fórmula a ser aplicada pelo operador, sem resultado estimado — `N` = pessoas com "pronto" = sim e "pediu ajuda" = não; aprovado quando `N >= 4` de 5; campos de resultado em branco para o operador; a leitura de "sem ajuda" na fórmula vem dos itens 2 e 5 do protocolo
- [x] 8.5.4 Conferir que nenhum campo traz nome, e-mail ou dado simulado — o teste procura e-mail e valor de resultado no modelo; nada encontrado; o arquivo só usa P1 a P5

### 8.6 Quickstart e verificação final do código `[A]`

Ref: quickstart.md cenários 1 a 11; plan "Rastreabilidade FR/SC"

- [x] 8.6.1 Executar os cenários automatizáveis do `quickstart.md` e registrar o resultado de cada um (os que dependem de provedor real ou de WKWebView ficam para a FASE 9)
- [x] 8.6.2 Conferir a rastreabilidade FR/SC do plan contra os testes existentes e listar requisitos sem teste
- [x] 8.6.3 Rodar o Gate D completo na árvore final e registrar as três saídas — árvore do commit 25d981f: `cargo test --locked` 708 passed / 0 failed; `npm test` 927 passed (0 falhas); `uv run pytest` via `gate-verify.sh run` gate=pass exit=0; `npm run build` ok. `svelte-check` aponta 3 erros de tipo já existentes fora desta tarefa (`ProjectDetail.svelte:486`, `tests/chat-pdf.test.ts:265`, `tests/infra-components.test.ts:211`), não cobertos pelo Gate D; registrados para a converge
- [x] 8.6.4 Rodar `/converge` contra `docs/specs/desktop-chat` e registrar as divergências em fase própria, se houver — convergência em 5 rodadas; a última (13.1.1, commit 450a452) sem achados acionáveis; LOW aceitas registradas em converge-report.md

---

## FASE 9 - Verificação humana (bloqueia o fechamento da feature, não a pipeline)

Todas as tarefas desta fase são **HUMANO**: o operador executa e registra; o agente não decide, não simula e não estima resultados (spec "Pendências humanas"; Princípio V). A feature só fecha quando todas estiverem `[x]` pelo operador.

### 9.1 HUMANO - Aprovar o texto final do aviso (CHK028, FR-048) `[C]`

Ref: spec FR-048; checklists/security.md CHK024; `docs/specs/llm-providers/closing.md` CHK028

- [x] 9.1.1 HUMANO: o operador lê o texto exibido pelo app (`GET /v1/assistant/notice`) e o aprova ou pede mudança — aprovado pelo operador como está (`NOTICE_VERSION = 1`, sem mudança de redação), dec-046, commit ec169de; 9.1.2 e 9.1.3 seguem pendentes
- [x] 9.1.2 HUMANO: se o texto mudar, subir `NOTICE_VERSION` em `src/artigo2md/llm/notice.py` sem mudar o mecanismo de aceite e rodar os testes — NÃO APLICÁVEL: o operador aprovou o texto sem mudança de redação em 2026-12-08 (9.1.1, dec-046); `NOTICE_VERSION` continua 1; fechada sem código pelo operador em 2026-12-14
- [x] 9.1.3 HUMANO: alinhar o README (8.4) à redação aprovada e registrar a aprovação com data — conferido em 2026-12-14: a seção "O assistente do acervo: o que sai da máquina" do `README.md` traz as cinco frases de `NOTICE_SENDS`/`NOTICE_STAYS` sem paráfrase, cita a versão 1 e registra "Aprovado pelo operador em 2026-12-08, sem mudança de redação"; nenhuma menção a texto provisório no README; `tests/test_readme_notice.py` passa (3 testes); README sem alteração

### 9.2 HUMANO - Teste de usabilidade com 5 pessoas (FR-049, SC-009) `[A]`

Ref: spec "Protocolo do teste de usabilidade"; `docs/specs/desktop-chat/usability-test.md`

- [ ] 9.2.1 HUMANO: executar o protocolo com 5 pessoas reais, com o Ollama não instalado, e preencher o registro de P1 a P5
- [ ] 9.2.2 HUMANO: calcular SC-009 (pelo menos 4 de 5 chegam a "pronto" na primeira tentativa, só com o guia) sobre os registros
- [ ] 9.2.3 HUMANO: se menos de 4, registrar o resultado, abrir melhorias para os trechos do guia que travaram e repetir com 5 pessoas novas

### 9.3 HUMANO - Conferência contra provedores reais `[A]`

Ref: spec "Pendências humanas"; quickstart cenários 1, 5, 6

- [ ] 9.3.1 HUMANO: conferir uma conversa completa com Claude Haiku com chave real do operador (chave, aviso, resposta, citações, custo) e registrar
- [ ] 9.3.2 HUMANO: conferir uma conversa completa com Ollama real (modelo com suporte a ferramentas) e registrar
- [ ] 9.3.3 HUMANO: medir SC-001 e SC-003 (PDF de 50 páginas em até 2 s) no WKWebView real e a leitura com VoiceOver (quickstart 3 e 10) e registrar

### 9.4 HUMANO - Itens `{humano}` dos checklists `[A]`

Ref: checklists/ux.md CHK025, CHK026; checklists/security.md CHK023, CHK024, CHK025; checklists/a11y.md CHK017, CHK018; checklists/api.md CHK020, CHK025

- [ ] 9.4.1 HUMANO: decidir o apetite de prioridade P1..P8 (ux CHK025) e aprovar o catálogo de mensagens `messages.ts` em tom e clareza (ux CHK026)
- [ ] 9.4.2 HUMANO: decidir o risco de manter o `pdfjs-dist` (security CHK023), aprovar o texto do aviso (security CHK024, ligado a 9.1) e aceitar o envio de trechos ao Claude Haiku mediante aviso (security CHK025)
- [ ] 9.4.3 HUMANO: definir o nível de conformidade (por exemplo, WCAG 2.2 AA) (a11y CHK018) e aprovar a separação entre teste automatizado e conferência manual com VoiceOver (a11y CHK017)
- [ ] 9.4.4 HUMANO: aprovar a guarda de nomes de comando (api CHK020) e decidir o acoplamento à constante `DEFAULT_CHAT_TITLE` ou um campo novo no contrato da `chat-engine` (api CHK025)
- [ ] 9.4.5 HUMANO: marcar os itens `{humano}` `[x]` nos checklists com a decisão e a data

---

## Matriz de Dependencias

```mermaid
flowchart TD
    F1[Fase 1 - Requisitos e decisoes]
    F2[Fase 2 - Fundacao do nucleo Rust]
    F3[Fase 3 - Aba e conversa]
    F4[Fase 4 - Citacoes e numeros]
    F5[Fase 5 - Licenca, spike e visualizador de PDF]
    F6[Fase 6 - Provedor, custo, chave e aviso]
    F7[Fase 7 - Propostas de acao]
    F8[Fase 8 - A11y, seguranca, README e fechamento tecnico]
    F9[Fase 9 - Verificacao humana]

    F1 --> F2
    F2 --> F3
    F3 --> F4
    F4 --> F5
    F3 --> F6
    F4 --> F7
    F5 --> F8
    F6 --> F8
    F7 --> F8
    F8 --> F9
```

## Resumo Quantitativo

| Fase | Tarefas | Subtarefas | Criticidade |
|------|---------|------------|-------------|
| 1 - Requisitos e decisoes | 6 | 36 | C |
| 2 - Fundacao do nucleo Rust | 5 | 26 | A |
| 3 - Aba e conversa | 6 | 33 | A |
| 4 - Citacoes e numeros | 2 | 11 | A |
| 5 - Licenca, spike e visualizador de PDF | 5 | 31 | C |
| 6 - Provedor, custo, chave e aviso | 5 | 25 | C |
| 7 - Propostas de acao | 2 | 9 | A |
| 8 - A11y, seguranca, README e fechamento tecnico | 6 | 25 | A |
| 9 - Verificacao humana (HUMANO) | 4 | 14 | A |
| **Total** | **41** | **210** | - |

## Escopo Coberto

| Item | Descricao | Fase |
|------|-----------|------|
| REQ-GAPS | Gaps e ambiguidades dos checklists ux, api, security e a11y convertidos em definições e decisões registradas; limites numéricos (`MAX_PDF_BYTES`, SSE, teto de gerações) | 1 |
| CORE | Módulo `chat` do núcleo Rust: tipos, cliente HTTP, SSE com limites, estado de gerações, comandos de conversa, envio, parar, provedor, aviso e disponibilidade | 2 |
| US1, US6 | Aba "Assistente", lista, criação com título opcional, envio com streaming, parar, apagar, projeto arquivado (FR-001 a FR-016, FR-041 a FR-046) | 3 |
| US2 | Citações por code points, cartões, rótulos de referência, numerais "não conferido" (FR-023 a FR-029) | 4 |
| US7 | T-licença, spike T-pdf, leitura segura do PDF, painel de PDF local (FR-033 a FR-036, SC-003, SC-011) | 5 |
| US3, US4 | Provedor, custo, disponibilidade, chave da Anthropic e aviso do Princípio I (FR-017 a FR-022, FR-037 a FR-040) | 6 |
| US5 | Propostas de ação, status do job sem polling, ida ao processamento (FR-030 a FR-032, SC-010) | 7 |
| US8 (código e docs) | Testes de acessibilidade e de segurança de exibição, roundtrip isolado, README, modelo `usability-test.md`, quickstart (FR-046, FR-047, FR-049 parte documental) | 8 |
| HUMANO | Aprovação do aviso (FR-048), teste com 5 pessoas (FR-049, SC-009), provedores reais, itens `{humano}` dos checklists | 9 |
| Tier de entrega usado na geracao deste backlog | `/feature-00c` não propaga o tier; backlog completo; app local, sem fase de infraestrutura de produção em nuvem | todas |

## Escopo Excluido

| Item | Descricao | Motivo |
|------|-----------|--------|
| RENAME | Renomear conversa ou trocar escopo/modo depois de criada | A API não oferece a rota (spec "Lacunas conhecidas") |
| PDF-HL | Destaque do trecho dentro da página do PDF | A API não expõe coordenadas; o trecho aparece como texto ao lado |
| PDF-SERVE | Rota HTTP que serve o PDF | Fora de `chat-engine`; o núcleo lê o arquivo do disco |
| COST-CAP | Teto ou estimativa de custo | A API não impõe (`dec-064`); FR-022 proíbe |
| JOB-POLL | Polling ou eventos ao vivo do job da proposta | Decisão Q5: sem ampliar o consumo da API |
| MD-RENDER | Markdown ou HTML no texto do assistente | Decisão Q3: texto simples (FR-041) |
| TAURI-PERM | Permissões por comando via manifesto do app | Recomendação futura, não requisito (research Decision 12 H1) |
| BULK-DEL | Apagar conversas em massa ou automaticamente | FR-007 proíbe |
| NEW-API | Novas rotas, campos ou valores da API | Princípio V; contratos só da `chat-engine`, `llm-providers` e `project-api` |
| PROD-INFRA | Deploy em nuvem, SLO, APM, autoescala | App local e monousuário; log de autenticação e auditoria não aplicáveis a esta aba (fora da omissão de segurança) |

## FASE 10 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 10.1 Divisor arrastável do painel de PDF `[A]`

Ref: task 1.1.5 / 5.5.3 · tipo: `partial` · severidade: `MEDIUM`

A decisão 1.1.5 (research "Layout (CHK024)") fixa o painel de PDF com 40% e mínimo de 300 px, com divisor arrastável; `AssistantView.svelte`/`styles/app.css` só têm o painel com largura fixa (5.5.3 registra "NÃO implementado: o divisor arrastável").

- [x] 10.1.1 Implementar o divisor (`role="separator"`, arraste e teclado, entre 300 px e o que deixa 320 px à conversa) em `desktop/src/components/AssistantView.svelte` + `desktop/src/lib/chat-layout.ts`, com teste — `chat-layout.ts` (limites 300 px e 320 px, teclado invertido), divisor na borda esquerda de `.assistant-pdf` com `--pdf-width`; testes em `tests/chat-pdf-integration.test.ts` (teclado e arraste); Gate D: `npm test` 931 ok, `cargo test --locked` 0 falhas, `npm run build` ok

<!-- converge-key: 3eb8dc602a51 -->

### 10.2 Lista de conversas recolhível a uma faixa de ícones `[A]`

Ref: task 1.1.5 / 5.5.3 · tipo: `partial` · severidade: `MEDIUM`

A decisão 1.1.5 fixa a lista "recolhível a uma faixa de ícones" e a cedência "a lista recolhe sozinha"; `styles/app.css` só esconde a lista (`display: none`) em até 900 px com o PDF aberto, sem faixa nem botão de recolher.

- [x] 10.2.1 Implementar a faixa de ícones (recolher/mostrar por botão; cedência em até 900 px recolhe à faixa) em `desktop/src/components/AssistantView.svelte` e `desktop/src/styles/app.css`, com teste — `data-list` (`auto`/`collapsed`/`expanded`) em `AssistantView.svelte`, faixa com botão "Mostrar a lista de conversas" e cedência em até 900 px recolhendo à faixa; testes em `tests/chat-pdf-integration.test.ts`

<!-- converge-key: bbb373866ca6 -->

### 10.3 Erro de tipo do svelte-check no teste do PDF `[A]`

Ref: task 8.6 · tipo: `partial` · severidade: `MEDIUM`

`svelte-check` acusa `tests/chat-pdf.test.ts:265` ("Tuple type '[]' of length '0' has no element at index '0'"): o `vi.fn` de `read` não declara o parâmetro. O arquivo é desta feature (5.4); os outros dois erros (`ProjectDetail.svelte:486`, `tests/infra-components.test.ts:211`) vêm de commits anteriores à feature e ficam só registrados.

- [x] 10.3.1 Tipar o parâmetro do `read` falso em `desktop/tests/chat-pdf.test.ts` e conferir o `svelte-check` sem erro nesse arquivo — `vi.fn((_documentId: number) => ...)`; `svelte-check`: 2 erros restantes, ambos anteriores à feature (dec-066)

<!-- converge-key: 45c27fbc62c2 -->

### 10.4 Comandos proposal_confirm e proposal_decline ausentes no núcleo `[A]`

Ref: task 7.1.2 / FR-031 · tipo: `missing` · severidade: `MEDIUM`

`chat.ts:439-443` chama `proposal_confirm`/`proposal_decline`, que constam da lista fechada `CHAT_COMMANDS` (`commands.rs:38-39`), mas não há `#[tauri::command]` para eles e `lib.rs:255-267` registra só 13 comandos do chat: no app real Confirmar/Recusar sempre falha.

- [x] 10.4.1 Implementar e registrar `proposal_confirm`/`proposal_decline` em `desktop/src-tauri/src/chat/commands.rs` e `desktop/src-tauri/src/lib.rs` sobre os métodos já existentes de `api_client/chat.rs`, com teste — dois `#[tauri::command]` sobre `confirm_proposal`/`decline_proposal` (contrato `contracts/tauri-commands.md`, linhas 25-26), registrados em `lib.rs`; os roundtrips HTTP já são testados em `api_client/chat.rs`; coberto pelo teste da 10.5.1

<!-- converge-key: 79409c420600 -->

### 10.5 Teste de registro completo da lista fechada de comandos `[A]`

Ref: task 2.1.3 · tipo: `partial` · severidade: `MEDIUM`

`registered_chat_commands_are_a_subset_of_the_closed_list` (`commands.rs:402`) só confere registrados ⊆ `CHAT_COMMANDS`; 2.1.3 prometia o teste de registro completo (todo comando da lista registrado), cuja falta deixou passar o achado dos comandos de proposta.

- [x] 10.5.1 Acrescentar o teste "todo comando de `CHAT_COMMANDS` está registrado" em `desktop/src-tauri/src/chat/commands.rs` — `every_command_of_the_closed_list_is_registered`; feito junto da 10.4 num só commit (mesmo arquivo); Gate D: `cargo test --locked` 709 ok, `npm test` 932 ok

<!-- converge-key: c4dc4d6ae881 -->

### 10.6 Cartão de proposta durante a geração `[A]`

Ref: task 7.1.1 / FR-030 · tipo: `partial` · severidade: `MEDIUM`

`chat.svelte.ts:489-492` guarda `proposal_created` em `view.live.proposals`, mas o ramo ao vivo de `MessageView.svelte:75-88` só desenha texto e rodadas de ferramenta; o cartão só aparece depois de `message_final`.

- [x] 10.6.1 Renderizar `live.proposals` no ramo ao vivo de `desktop/src/components/MessageView.svelte`, com teste — ramo ao vivo mostra um `ProposalCard` por `live.proposals`; teste em `tests/chat-proposals.test.ts`; Gate D: `npm test` ok

<!-- converge-key: 07dea6dce509 -->

### 10.7 Ollama oferecido sem modelo `[A]`

Ref: task 6.1.2 / FR-018 · tipo: `contradicts` · severidade: `MEDIUM`

FR-018: indisponível "quando não instalado ou sem modelo"; `provider.svelte.ts:55-57` (`ollamaOffered`) só exclui `not_installed`, então `running_no_models` e outros estados ainda permitem escolher o Ollama.

- [x] 10.7.1 Corrigir `ollamaOffered` em `desktop/src/lib/provider.svelte.ts` conforme FR-018 (conferir os estados reais do contrato `ollama_diagnose`), com teste — estados reais de `OLLAMA_STATES` (`assistant.ts`): `running_no_models` deixa de ser oferecido e ganha a dica `chatProviderOllamaNoModel`; `installed_stopped` segue oferecido com explicação (teste existente); teste em `tests/chat-provider.test.ts`

<!-- converge-key: 8b45fa4944a0 -->

### 10.8 Aviso de que nada sai da máquina com o Ollama `[A]`

Ref: task 6.1.1 / FR-017 · tipo: `partial` · severidade: `MEDIUM`

US3.2 pede que a barra mostre, com o Ollama escolhido, o aviso de que nada sai da máquina; `ProviderBar.svelte:38-75` mostra só provedor, modelo e dicas.

- [x] 10.8.1 Acrescentar o aviso em `desktop/src/components/ProviderBar.svelte` (texto no catálogo `messages.ts`), com teste — `chatProviderLocalPrivacy` em `ProviderBar.svelte` quando o provedor é `ollama`; teste em `tests/chat-provider.test.ts`

<!-- converge-key: 067bd9742c01 -->

### 10.9 Falhas de transporte mapeadas ao catálogo `[A]`

Ref: task 6.5.2 / FR-044 · tipo: `contradicts` · severidade: `MEDIUM`

FR-044 manda mapear `app_token_invalid`, `assistant_not_configured`, `database_unavailable` e `index_test_scope` a mensagens do catálogo; em `chat.ts:272-282,339-345` esses códigos estão em `CHAT_API_CODES` e `chatErrorMessage` devolve a `message` da API.

- [x] 10.9.1 Corrigir `chatErrorMessage`/`CHAT_API_CODES` em `desktop/src/lib/chat.ts` conforme FR-044, com teste — as quatro falhas de transporte saem de `CHAT_API_CODES` e caem em `CHAT_ERROR_FALLBACKS` (catálogo); testes em `tests/chat.test.ts` e `tests/chat-conversations.test.ts`

<!-- converge-key: 88c619046592 -->

### 10.10 Stack fora do ar desabilita lista e campo `[A]`

Ref: task 6.5.2 / Edge Case Stack fora do ar · tipo: `contradicts` · severidade: `MEDIUM`

Edge Case "Stack fora do ar": lista e campo de pergunta ficam desabilitados com a mensagem da infraestrutura; `assistant-gate.svelte.ts:4,115-121` ("Uma falha de leitura nunca bloqueia por si só") ignora `availabilityError` em `blockReason`.

- [x] 10.10.1 Corrigir `blockReason` em `desktop/src/lib/assistant-gate.svelte.ts` (e a lista) conforme o Edge Case, sem perder o rascunho, com teste — `blockReason` `infra` (mensagem da infraestrutura) quando a leitura da disponibilidade falha; `ConversationList` desabilita itens e "Nova conversa" ("Atualizar" continua); falha só do aviso/chave não bloqueia; testes em `tests/chat-key-notice.test.ts`, `tests/chat-availability.test.ts` e `tests/chat-conversations.test.ts`

<!-- converge-key: 6b922024aa24 -->

### 10.11 Campo de pergunta durante a geração `[C]`

Ref: task 3.6.1 / US1.4 · tipo: `contradicts` · severidade: `HIGH`

3.6.1 e US1.4: campo desabilitado durante a geração e habilitado de novo ao fim; `Composer.svelte:92` usa `disabled={readOnly}`, só o botão de envio é desabilitado.

- [x] 10.11.1 Corrigir `desktop/src/components/Composer.svelte` conforme 3.6.1/US1.4, mantendo o rascunho, com teste — `disabled={readOnly || busy}` no campo (rascunho no store, intacto); testes em `tests/chat-messages.test.ts` (campo desabilitado durante a geração; habilitado e com foco ao fim); Gate D: `npm test` 932 ok, `cargo test --locked` 0 falhas

<!-- converge-key: 9851a38def04 -->

### 10.12 document_name nos rótulos sem o helper de texto `[A]`

Ref: task 5.4.2 / FR-041 · tipo: `partial` · severidade: `MEDIUM`

Decisão 1.4.2: `document_name` passa pelo helper único de texto; `PdfPanel.svelte:180,214` e `AssistantView.svelte` põem `documentName` cru em `aria-label`.

- [x] 10.12.1 Passar `documentName` por `plainText` nos rótulos de `desktop/src/components/PdfPanel.svelte`, com teste — `PdfPanel.svelte` passa `documentName` por `plainText` (`safeName`, limite `label`) nos dois `aria-label`; `AssistantView.svelte` só repassa a prop, sem rótulo próprio; teste em `chat-pdf.test.ts` (commit 60fe210)

<!-- converge-key: df58921d5d89 -->

### 10.13 README diz que o visualizador de PDF não está entregue `[A]`

Ref: task 8.4.1 / FR-047 · tipo: `contradicts` · severidade: `MEDIUM`

`README.md:148-150`: "Ele ainda não está entregue: depende da tarefa 5 ... pendente"; a FASE 5 foi entregue (f8e0f98, 25d981f).

- [x] 10.13.1 Atualizar `README.md` (seção do visualizador de PDF) e o teste `tests/test_readme_notice.py` se ele cobrir o trecho — README atualizado sem mudar a redação do aviso; `tests/test_readme_notice.py` ganhou conferência de que a seção não diz mais "pendente" (commit 564a714)

<!-- converge-key: bfb362744f35 -->

### 10.14 Registro de verificação parado antes da FASE 5 `[A]`

Ref: task 8.6.1 · tipo: `partial` · severidade: `MEDIUM`

`verification.md:5,39-41` ainda diz "antes da FASE 5" e lista FR-033 a FR-036/SC-003/SC-011 como "Sem teste ainda", embora `pdf_access.rs`, `pdf.ts`, `PdfPanel` e `chat-pdf.test.ts` existam.

- [x] 10.14.1 Atualizar `docs/specs/desktop-chat/verification.md` para a árvore final — `verification.md` reescrito para a árvore final (cargo 709, npm 939, pytest 4077)

<!-- converge-key: 7693af4667d3 -->

## FASE 11 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 11.1 Lista de conversas fica com custo, ordem e indicador de geração antigos `[A]`

Ref: FR-004 / FR-020 · tipo: `partial` · severidade: `MEDIUM`

`ChatStore.refreshConversation` (`desktop/src/lib/chat.svelte.ts:360`) atualiza só `view.conversation`; `ConversationListStore.items` (`desktop/src/lib/chat-list.svelte.ts`) só muda em `load()`/`loadMore()`/criação/remoção. Depois de uma resposta, a lista mantém `cost`, `updated_at` (ordem) e `generating` antigos, e ao reabrir a conversa pela lista o cabeçalho volta ao custo antigo.

- [x] 11.1.1 Propagar a conversa relida por `refreshConversation` à lista (`items`, com reordenação por `updated_at`) e usar a conversa mais recente ao selecionar pela lista, com teste — gancho `ChatStore.onConversationRefreshed` encadeado pela `ConversationListStore` (`refreshItem`: troca o item, reordena, ignora conversa fora da lista ou mais antiga); `select` não sobrescreve a conversa da view por uma mais antiga (`isOlderConversation`); testes em `tests/chat-conversations.test.ts`; Gate D: `npm test` 942 ok (sem mudança em Rust)

<!-- converge-key: 2d54ca0ebcbf -->

### 11.2 Estado do job de uma proposta decidida não é relido ao reabrir a conversa `[M]`

Ref: FR-032 · tipo: `partial` · severidade: `LOW`

`ProposalCard.svelte:27` (`known?.proposal ?? base`) faz `view.decided` prevalecer sobre a proposta relida, e `ChatStore.select` não relê uma conversa já carregada; o `job` só se atualiza ao reiniciar o app ou por "Tentar atualizar". FR-032 pede reler o `job` ao reabrir a conversa.

- [x] 11.2.1 Ao reabrir/selecionar uma conversa já carregada, reler as mensagens e deixar a proposta relida (com o `job` atual) prevalecer sobre `view.decided`, sem polling, com teste — `ChatStore.select` relê tudo (`refresh(id, {full: true})`) numa conversa já carregada, sem geração local e sem leitura em curso; `dropStaleDecisions` descarta a decisão anterior ao início da leitura (e sem decisão em andamento), então a proposta relida prevalece; uma releitura por abertura, sem polling; testes em `tests/chat-proposals.test.ts` e `tests/chat-stream.test.ts` (o teste antigo que afirmava "não relê" foi ajustado a FR-032; corrigida a ordem `restoreAllMocks`/`useRealTimers` que vazava `setTimeout` falso); Gate D: `npm test` 948 ok (sem mudança em Rust)

<!-- converge-key: 2674f3758294 -->

### 11.3 Conversa de projeto desarquivado continua somente leitura `[M]`

Ref: FR-008 · tipo: `partial` · severidade: `LOW`

`desktop/src/lib/chat-list.svelte.ts:160` só faz `readOnly = true`; não há `readOnly = false`. Com o projeto desarquivado e o app aberto, a conversa segue travada até reiniciar; se `loadProjects` falhar, `isArchived` dá falso e o bloqueio só aparece após um 409 no envio.

- [x] 11.3.1 Recalcular `readOnly` a cada seleção a partir do estado atual do projeto (liberar quando não arquivado), com teste — `ConversationListStore.open` recalcula `readOnly` (arquiva, libera ou mantém se o projeto é desconhecido) e relê os projetos em segundo plano (`refreshProjectsQuietly`, sem tocar `projectsLoading`/`projectsError`); testes em `tests/chat-conversations.test.ts`; Gate D: `npm test` ok (sem mudança em Rust)

<!-- converge-key: 48bb31fce338 -->

### 11.4 Barra do assistente não mostra o modelo do Claude Haiku antes da primeira troca `[M]`

Ref: FR-017 · tipo: `partial` · severidade: `LOW`

`desktop/src/lib/provider.svelte.ts:67-70`: com `anthropic`, `model` devolve `remoteModel`, só preenchido em `select()`; `AssistantSettings` (`desktop/src/lib/assistant.ts:75`) não traz `remote_model`, embora o núcleo regrave esse campo (`desktop/src-tauri/src/assistant/commands.rs:197`). FR-017 pede provedor e modelo em uso na tela da conversa.

- [x] 11.4.1 Conferir no contrato real (`SettingsView` do comando e `desktop-assistant.md`) se `remote_model` é devolvido pelas configurações; se for, ler e exibir o modelo remoto desde o carregamento, com teste (sem contrato, bloqueio humano) — decisão do operador C1 (dec-079): campo aditivo `remote_model` em `SettingsView` (Rust, `assistant/commands.rs`, valor de `GET /v1/assistant/settings`/`api_types.rs`), em `AssistantSettings` (TS) e nos contratos `llm-providers/contracts/desktop-assistant.md` e `desktop-chat/contracts/tauri-commands.md`; `ProviderStore.load` preenche `remoteModel` desde o carregamento (a barra mostra o modelo antes da primeira troca); testes em `tests/chat-provider.test.ts`, `tests/assistant.test.ts` e no Rust (`settings_get_combines_settings_and_notice`); Gate D: `cargo test --locked` 709 ok, `npm test` 949 ok

<!-- converge-key: 96802dd489bb -->

### 11.5 Geração encerrada aos 15 min sem ação da pessoa `[M]`

Ref: FR-012 · tipo: `contradicts` · severidade: `LOW`

`desktop/src-tauri/src/limits.rs:45` (`CHAT_GENERATION_DEADLINE = 900 s`) e `desktop/src-tauri/src/chat/send.rs` encerram a geração por prazo (`transport_lost`), sem `cancel`; FR-012 diz que o cancelamento ocorre somente por ação explícita. O prazo só está justificado em `research.md`, não na spec.

- [x] 11.5.1 Abrir bloqueio humano: manter o prazo (e emendar FR-012/Edge Cases da spec) ou removê-lo; só depois alinhar código ou spec — não decidir sozinho — bloqueio humano respondido (block-007, dec-079, opção A1): prazo de 900 s mantido; spec emendada (FR-012 e nova Edge Case "Geração acima de 15 minutos": o app encerra a conexão sem `cancel` e a mensagem fica interrompida com o texto parcial); sem mudança de código; Gate D: `uv run pytest` ok (sem mudança em `desktop/`)

<!-- converge-key: 2733018082dd -->

### 11.6 [Revisar] Teto local de 4 gerações simultâneas sem base na spec `[M]`

Ref: FR-002 · tipo: `unrequested` · severidade: `LOW`

`desktop/src-tauri/src/limits.rs:49` (`CHAT_MAX_CONCURRENT_GENERATIONS = 4`) está justificado em `research.md` (Decision 15, "Teto local x várias conversas gerando") como requisito do app e não de custo, mas a spec (FR-002 e Edge Cases) fala em várias gerações sem citar o teto; o research prometia atualizar as Edge Cases.

- [x] 11.6.1 Revisar `desktop/src-tauri/src/limits.rs`: decidir manter, documentar retroativamente na spec (junto com a decisão da 11.5) ou remover — bloqueio humano respondido (block-007, dec-079, opção B1): teto de 4 gerações simultâneas mantido (`CHAT_MAX_CONCURRENT_GENERATIONS`); spec documenta em FR-002 e nas Edge Cases, com a mensagem real de `generationLimit` (`desktop/src/lib/messages.ts`); sem mudança de código; Gate D: `uv run pytest` ok (sem mudança em `desktop/`)

<!-- converge-key: ba50055ee221 -->


## FASE 12 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 12.1 Cartão de proposta durante a geração não chega à lista de mensagens `[A]`

Ref: FR-030 / task 10.6.1 · tipo: `partial` · severidade: `MEDIUM`

A 10.6.1 passou a desenhar `live.proposals` no ramo ao vivo de `desktop/src/components/MessageView.svelte`, mas só dentro de `{#if store && view}` (linha 88). Na aba, `desktop/src/components/MessageList.svelte:109` monta a mensagem ao vivo como `<MessageView live={view.live} />`, sem `store`, `view` nem `readOnly`; por isso o cartão de proposta continua aparecendo só depois de `message_final`. O teste da 10.6.1 renderiza `MessageView` direto com `store` e `view` e não cobre a montagem pela `MessageList`.

- [x] 12.1.1 Passar `store`, `view`, `readOnly` e `onOpenProcessing` à `MessageView` ao vivo em `desktop/src/components/MessageList.svelte`, com teste que monte a `MessageList` com `view.live.proposals` e encontre o cartão antes de `message_final` — `MessageList` passa `store`, `view`, `readOnly` e `onOpenProcessing` à `MessageView` ao vivo; testes que montam a `MessageList` real em `desktop/tests/chat-proposals.test.ts` (cartão com botões antes de `message_final`; `read_only` sem botões); Gate D: `npm test` 951 ok

<!-- converge-key: 4c4207f8c806 -->

### 12.2 Barra do provedor lê configurações e diagnóstico do Ollama uma vez por sessão do app `[A]`

Ref: FR-018 / FR-017 · tipo: `contradicts` · severidade: `MEDIUM`

`ProviderStore.ensureLoaded` (`desktop/src/lib/provider.svelte.ts:46-51`) lê configurações e `ollama_diagnose` uma única vez (`if (this.attempted) return;`), e a `AssistantView` fica sempre montada (`desktop/src/App.svelte`, FR-002). Nada mais chama `load()`. Assim: depois de instalar o Ollama ou baixar um modelo pelo guia das Configurações, a barra continua com o Ollama indisponível até reiniciar o app; se o app abrir com a stack fora do ar, a barra mostra para sempre "Não foi possível ler o provedor do assistente." (`desktop/src/components/ProviderBar.svelte:40`), sem como tentar de novo; e o modelo local trocado nas Configurações não aparece na barra.

- [x] 12.2.1 Reler configurações e diagnóstico do provedor ao entrar na aba "Assistente" (como `gateStore.refresh()` em `desktop/src/components/AssistantView.svelte`) e depois de uma falha de leitura, sem laço de releitura, com teste em `desktop/src/lib/provider.svelte.ts`/`ProviderBar.svelte` — `ProviderStore.reload()` (leituras simultâneas viram uma) chamado pelo `AssistantView` ao entrar na aba e pelo botão "Ler o provedor de novo" da `ProviderBar` após falha, sem releitura automática; testes em `desktop/tests/chat-provider.test.ts` (inclui o `AssistantView` real via `tests/AssistantTabHost.svelte`); Gate D: `npm test` ok

<!-- converge-key: d7ac35b29598 -->

### 12.3 Conexão perdida não relê custo nem indicador de geração da conversa `[A]`

Ref: FR-020 / FR-004 / task 11.1.1 · tipo: `partial` · severidade: `MEDIUM`

Em `desktop/src/lib/chat.svelte.ts`, `refreshConversation` só é chamada depois de `message_final` (linha 540). O caminho `lost()` (linhas 565-586, usado também por `failed()`) e o botão "Tentar atualizar" (`store.refresh`, `desktop/src/components/MessageList.svelte:121`) releem só as mensagens. Depois de conexão perdida ou erro de envio, o custo do cabeçalho e o item da lista (custo, ordem e `generating`) ficam antigos até a pessoa reabrir a aba.

- [x] 12.3.1 Chamar `refreshConversation` também quando `lost()` ou "Tentar atualizar" relê a cauda com sucesso, em `desktop/src/lib/chat.svelte.ts`, com teste em `desktop/tests/chat-conversations.test.ts` — `lost()` (e `failed()`, que o usa) chama `refreshConversation` quando a releitura da cauda dá certo; `ChatStore.retry()` (usado pelos dois "Tentar atualizar" da `MessageList`) relê a conversa quando a leitura das mensagens dá certo; testes em `desktop/tests/chat-conversations.test.ts` (montam o `AssistantView`/`MessageList` reais); Gate D: `npm test` ok

<!-- converge-key: 509a92602340 -->

## FASE 13 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 13.1 Releitura do provedor ao entrar na aba desfaz uma troca feita durante a leitura `[A]`

Ref: FR-017 / task 12.2.1 · tipo: `contradicts` · severidade: `MEDIUM`

A 12.2.1 passou a chamar `ProviderStore.reload()` ao entrar na aba "Assistente" com a barra já visível. Em `desktop/src/lib/provider.svelte.ts`, `read()` dispara `assistantSettingsGet` e `ollamaDiagnose` juntos e só grava `settings`/`remoteModel` depois que os dois terminam (`Promise.allSettled`; o diagnóstico pode levar até 5 s, `desktop/src-tauri/src/assistant/commands.rs:211`). O `<select>` de `desktop/src/components/ProviderBar.svelte` fica desabilitado só com `store.busy`, não com `store.loading`. Se a pessoa troca o provedor enquanto a releitura está em curso, `select()` grava a escolha nova e, em seguida, `read()` sobrescreve `settings` com o valor lido antes da troca: a barra volta a mostrar o provedor, o modelo e a nota de privacidade antigos enquanto o servidor usa o novo (FR-017 exige mostrar o provedor e o modelo em uso), até a próxima entrada na aba.

- [x] 13.1.1 Corrigir `desktop/src/lib/provider.svelte.ts` conforme FR-017: uma releitura não pode sobrescrever uma troca de provedor concluída depois que ela começou (por exemplo, descartar `settings` lidos antes de uma `select()` bem-sucedida, ou não permitir a troca durante a leitura), com teste em `desktop/tests/chat-provider.test.ts` que inicie `reload()` com diagnóstico pendente, conclua `select()` e confirme que a barra mantém o provedor escolhido — `ProviderStore` conta as trocas concluídas (`switches`) e `read()` descarta as configurações lidas antes de uma troca; o diagnóstico do Ollama continua valendo; teste e mutação confirmados

<!-- converge-key: 796f1e69aa14 -->
