# Feature Specification: Aba "Assistente" no app desktop (desktop-chat)

**Feature**: `desktop-chat`
**Created**: 2026-12-08
**Status**: Draft

> **Origem**: item 14 do roadmap da versão desktop macOS (fonte: `docs/roadmap.md`, entrada `desktop-chat`), com base no briefing 2.0 (fonte: `docs/briefing.md`) e na constitution 2.0.0 (fonte: `docs/constitution.md`). Depende de `chat-engine` (rotas `/v1/conversations`, fonte: `docs/specs/chat-engine/contracts/chat-http.md`) e de `llm-providers` (chave, aviso, provedor e disponibilidade, fonte: `docs/specs/llm-providers/contracts/assistant-http.md` e `docs/specs/llm-providers/contracts/desktop-assistant.md`). Herda o app de `desktop-shell` (faixa de ícones, abas, painéis e barra de status, estilo JetBrains) e os projetos de `desktop-projects`.
>
> **Regra de veracidade (Constitution V)**: nesta spec, rotas, campos, eventos, estados, códigos de erro e limites da API só aparecem quando vêm dos contratos publicados da `chat-engine` e da `llm-providers` ou do código deles neste repositório (`src/artigo2md/api/`, `src/artigo2md/llm/`); a seção "Contratos que esta feature consome" cita a fonte de cada um. Tudo o que a feature precisaria e a API **não** expõe está em "Lacunas conhecidas". Nomes de comandos Tauri, componentes e bibliotecas novos são decisão do `plan`, não desta spec. Valores marcados `[PROPOSTA — a validar no plan]` são metas de projeto, não dado de sistema externo.
>
> **Decisões de infraestrutura**: N/A (o app é local e monousuário; sem agendamento, sem rotação de chaves, sem refresh de token, sem multi-réplica, sem backup próprio; a persistência das conversas é da `chat-engine`, no banco da stack).

## Clarifications

### Session 2026-12-08

- Q: Como o app define o título de uma conversa nova (não há rota para renomear depois)? → A: campo opcional de título ao criar a conversa; em branco, o app não envia `title` e a lista mostra o nome do escopo e a data (FR-004, FR-005, US1.1, US6.1).
- Q: O que acontece com a resposta em andamento ao trocar de conversa ou de aba? → A: a geração continua em segundo plano (SSE aberto); a barra de status indica geração em andamento; o app não cancela ao sair (FR-002, FR-003, FR-012, Edge Cases).
- Q: Como exibir o texto do assistente? → A: texto simples, preservando as quebras de linha; sem Markdown e sem HTML; links aparecem como texto (FR-041, FR-042).
- Q: Onde abre o visualizador de PDF ao acionar "Abrir PDF"? → A: num painel ao lado da conversa, dentro da aba "Assistente" (nem nova aba, nem janela separada) (US2.4, FR-024, FR-033).
- Q: Como o cartão de proposta confirmada mantém o status do job? → A: mostra o status vindo da resposta da confirmação, relê ao reabrir a conversa (campo `job` de `ActionProposal`) e leva à área de processamento do app; sem polling e sem assinatura de eventos ao vivo, ou seja, sem ampliar o consumo da API (US5.2, US5.6, FR-032).

## Contratos que esta feature consome

Cada linha cita a fonte. Nada fora desta lista pode ser assumido pela interface.

| Uso na tela | Rota ou comando | Fonte |
|-------------|-----------------|-------|
| Lista de conversas, com filtro por projeto e paginação (`limit` 1..500, padrão 100; `offset`) | `GET /v1/conversations` | `chat-http.md` |
| Criar conversa (`project_id` inteiro ou `null` = todos os projetos; `title` opcional; `mode` `full`/`read_only`, imutável) | `POST /v1/conversations` | `chat-http.md` |
| Ler uma conversa (`Conversation`, com `generating` e `cost`) | `GET /v1/conversations/{id}` | `chat-http.md` |
| Histórico de mensagens (`Message`), por `id` crescente | `GET /v1/conversations/{id}/messages` | `chat-http.md` |
| Apagar a conversa (204; 409 `conversation_busy` com geração ativa) | `DELETE /v1/conversations/{id}` | `chat-http.md` |
| Perguntar e receber a resposta em SSE (`content` de 1 a 4000 caracteres) com os eventos `message_started`, `text_delta`, `tool_round`, `proposal_created` e `message_final` | `POST /v1/conversations/{id}/messages` | `chat-http.md`; `src/artigo2md/api/routes/conversations.py` (`MAX_CONTENT_CHARS = 4000`) |
| Cancelar a geração (idempotente) | `POST /v1/conversations/{id}/cancel` | `chat-http.md` |
| Confirmar ou recusar uma proposta de ação | `POST .../proposals/{proposal_id}/confirm` e `.../decline` | `chat-http.md` |
| Estado de disponibilidade (`ready`/`unavailable`, `missing`, `message`) | `GET /v1/assistant/availability` | `assistant-http.md`; `docs/specs/llm-providers/data-model.md` |
| Escolha do provedor (`provider` `anthropic`\|`ollama`, `remote_model`, `local_model`) | `GET`/`PUT /v1/assistant/settings` | `assistant-http.md` |
| Aviso do Princípio I (`version`, `leaves_machine`, `stays_local`, `accepted`) e aceite por versão | `GET /v1/assistant/notice`, `PUT /v1/assistant/notice-acceptance` | `assistant-http.md`; `src/artigo2md/api/routes/assistant.py` |
| Chave da Anthropic (guardada no Keychain; só `present`, `suffix` e `delivered` voltam) | comandos `assistant_key_save`, `assistant_key_remove`, `assistant_key_status` | `desktop-assistant.md` |
| Estado do Ollama e passos do guia (`OllamaDiagnosis`, `GuideStep`) | comandos `ollama_diagnose`, `ollama_guide` | `desktop-assistant.md`; `desktop/src/lib/assistant.ts` |
| Localizar o documento de um trecho (`path`, `status`) e projetos ativos | `GET /v1/documents/{document_id}`, `GET /v1/projects` | `docs/specs/project-api/contracts/http-api.md` |
| Estado da `Job` de uma proposta confirmada (`status`, `error_summary`) | campo `job` de `ActionProposal` | `chat-http.md`; `http-api.md` (`Job`) |

Todas as rotas do chat e do assistente exigem o token do app (`Authorization: Bearer`), que o núcleo do app (Rust) guarda; a interface Svelte nunca o vê. Os comandos Tauri que a interface chamará para as rotas do chat são decisão do `plan`.

## Lacunas conhecidas (o que a API NÃO expõe)

- **Não há rota para renomear conversa** nem para trocar o escopo ou o modo depois de criada (`chat-http.md`: `mode` imutável; escopo fixado em `POST /v1/conversations`). O app não oferece renomear nem mudar escopo; o título só pode ser dado na criação. Quando o app não envia `title`, a API devolve o título padrão da `chat-engine` (`DEFAULT_CHAT_TITLE`, fonte: `src/artigo2md/store/models.py`), e `Conversation.title` é sempre texto, nunca nulo (`chat-http.md`); como a lista deve mostrar escopo e data nesse caso, como reconhecer "sem título" a partir do valor devolvido (o app já sabe se enviou título ao criar, mas não ao reabrir) é decisão do `plan`, sem inventar campo novo.
- **Não há rota para servir o arquivo PDF.** A API devolve só `document_id`, `document_name`, página e texto do trecho. O arquivo é lido do disco pelo app, no caminho `path` do documento (`GET /v1/documents/{document_id}`), com as regras de acesso ao disco já usadas pelo app em `desktop-projects`.
- **Não há coordenadas do trecho na página.** `passage` traz `page_kind`, `page_start`, `page_end` e `text`; destacar o trecho dentro da página do PDF não é possível sem inventar posição. O trecho citado é mostrado como texto ao lado do PDF.
- **O provedor é uma configuração global** (`PUT /v1/assistant/settings`), não um atributo da conversa; cada `Message` registra `provider` e `model` do que de fato respondeu.
- **Não há rota para aceitar o aviso com texto próprio do app**: o aviso e a versão vêm da API (`GET /v1/assistant/notice`); mudar o texto final muda `NOTICE_VERSION` em `src/artigo2md/llm/notice.py` (fonte: `docs/specs/llm-providers/closing.md`, CHK028).
- **A API não impõe teto de custo nem de gerações simultâneas entre conversas** (decisão `dec-064`); o app só mostra o custo acumulado.
- **O núcleo Tauri ainda não tem comandos de chat nem de troca de provedor** (só `assistant_settings_get`, `assistant_local_model_set`, `assistant_ollama_port_get` e `assistant_ollama_port_set` para configurações); criá-los é trabalho desta feature, restrito às rotas acima.

## User Scenarios & Testing

### User Story 1 - Conversar com o acervo e ver a resposta chegando ao vivo (Priority: P1)

A pessoa abre a aba "Assistente" na faixa de ícones, escolhe o escopo (um projeto ativo ou todos os projetos), cria uma conversa, escreve uma pergunta e vê o texto da resposta aparecendo conforme chega, com uma indicação de progresso enquanto o assistente consulta o acervo.

**Why this priority**: é o núcleo do pedido do operador; sem ela as demais histórias não têm onde acontecer.

**Independent Test**: com a stack no ar, um projeto com documentos indexados e o assistente pronto (chave e aviso aceitos, ou Ollama pronto), criar uma conversa, perguntar e conferir que o texto cresce na tela antes de a resposta terminar e que a resposta final fica gravada (reabrir a conversa mostra o mesmo texto).

**Acceptance Scenarios**:

1. **Given** a aba "Assistente" aberta e um projeto ativo, **When** a pessoa escolhe o escopo "este projeto" (ou "todos os projetos"), informa ou não um título e cria a conversa, **Then** a conversa aparece na lista com o título informado (ou, se em branco, com o nome do escopo e a data) e o campo de pergunta fica habilitado.
2. **Given** uma conversa sem geração ativa, **When** a pessoa envia uma pergunta, **Then** a pergunta aparece na conversa, o campo de envio fica desabilitado, e o texto da resposta é acrescentado na tela a cada `text_delta` recebido, na ordem recebida.
3. **Given** uma resposta em andamento, **When** chega o evento `tool_round`, **Then** a tela mostra uma indicação de progresso em português ("Consultando o acervo", com o número da rodada) enquanto o texto ainda não terminou, e a indicação some quando chega `message_final` (obrigação (c), `dec-065`).
4. **Given** uma resposta em andamento, **When** a pessoa aciona "Parar", **Then** o app pede o cancelamento, a resposta termina como interrompida com o texto parcial visível e o campo de pergunta volta a ficar habilitado.
5. **Given** uma resposta terminada, **When** a pessoa fecha o app e o reabre, **Then** a conversa, as mensagens e o custo continuam na lista, lidos da API.
6. **Given** uma pergunta vazia ou acima de 4000 caracteres, **When** a pessoa tenta enviar, **Then** o app impede o envio e explica o limite antes de chamar a API.
7. **Given** uma resposta em andamento, **When** a pessoa troca para outra conversa ou para outra aba do app, **Then** a geração continua em segundo plano (o app não cancela), a barra de status indica que o assistente está gerando e, ao voltar à conversa, o texto recebido até então está na tela e continua crescendo até o fim.

---

### User Story 2 - Conferir as citações e abrir o PDF na página citada (Priority: P2)

Cada resposta mostra, junto do texto, cartões de citação. Um cartão mostra o documento, a página (ou intervalo), se a citação foi encontrada entre os trechos da conversa e o texto do trecho citado ao lado, para a pessoa conferir. O botão do cartão abre o PDF original dentro do app, na página citada.

**Why this priority**: a conferência de citações responde ao risco de dado inventado do briefing; abrir a página é o que dá valor à citação.

**Independent Test**: com uma resposta que cita dois trechos de páginas diferentes, abrir cada cartão e conferir que o visualizador abre o documento correto na página correta e que o trecho citado aparece ao lado do PDF.

**Acceptance Scenarios**:

1. **Given** uma resposta final com `annotations.citations`, **When** a mensagem é exibida, **Then** cada citação é marcada no texto na posição `start`/`end` (code points) e tem um cartão com `document_name`, `project_name`, a página e o `passage.text`.
2. **Given** um cartão com `status = verified`, **When** a pessoa o vê, **Then** o rótulo diz que o trecho foi **recuperado nesta conversa** e que a pessoa deve conferi-lo; nenhum texto, cor ou ícone o apresenta como "fato confirmado" ou "verificado" no sentido de verdadeiro (obrigação (d), `dec-066`).
3. **Given** uma citação com `status = unverified` e `passage` nulo, **When** a pessoa a vê, **Then** o cartão diz que a citação não corresponde a nenhum trecho recuperado, não oferece "Abrir PDF" e a marca no texto é visualmente distinta das verificadas.
4. **Given** um cartão com `page_kind = page` e `page_start = 4`, **When** a pessoa aciona "Abrir PDF", **Then** o visualizador abre, num painel ao lado da conversa dentro da aba "Assistente", o arquivo do documento na página 4 e mostra o trecho citado ao lado, sem que a pessoa precise sair da conversa nem da aba (nenhuma nova aba nem janela separada é aberta); a conversa continua visível e utilizável, e a pessoa pode fechar o painel.
5. **Given** `page_kind = range`, **When** a pessoa abre o cartão, **Then** o visualizador abre em `page_start` e o cartão mostra o intervalo `page_start`–`page_end`.
6. **Given** `page_kind = unknown`, **When** a pessoa vê o cartão, **Then** ele diz "página desconhecida" e o botão abre o documento na primeira página, sem afirmar uma página.
7. **Given** um trecho com `document_state` `changed`, `absent` ou `deleted` (ou `outdated`/`document_absent` verdadeiros), **When** a pessoa vê o cartão, **Then** o cartão avisa em português que o documento mudou ou não está mais disponível, e "Abrir PDF" só é oferecido se o arquivo existir no disco.
8. **Given** `annotations.numbers` com itens, **When** a resposta é exibida, **Then** os numerais `unverified` e `passage_text_only` aparecem marcados como "não conferido" e a mensagem mostra o aviso `numbers_unverified` posto pelo servidor; nenhum numeral é apresentado como conferido.

---

### User Story 3 - Escolher entre Claude Haiku e Ollama e ver o custo da conversa (Priority: P3)

A pessoa escolhe qual provedor responde: Claude Haiku (remoto, com a própria chave) ou Ollama (local, quando instalado). A tela mostra o custo acumulado da conversa e o custo de cada resposta, sem somar como valor o que não foi calculado.

**Why this priority**: o custo e a escolha do provedor são exigência do Princípio I (Exceção A) e obrigação (b) da `chat-engine`.

**Independent Test**: criar conversas respondidas por cada provedor (ou por provedores simulados) e conferir que o total mostra só o custo calculado e que as respostas não calculadas aparecem à parte.

**Acceptance Scenarios**:

1. **Given** o Ollama diagnosticado como não instalado, **When** a pessoa abre o seletor de provedor, **Then** "Ollama" aparece indisponível, com a explicação e o atalho para o guia nas Configurações, e "Claude Haiku" permanece escolhível.
2. **Given** o Ollama pronto com modelo local escolhido, **When** a pessoa escolhe "Ollama", **Then** o app grava a escolha (`PUT /v1/assistant/settings`), a barra do assistente mostra o provedor e o modelo em uso e o aviso de que nada sai da máquina.
3. **Given** uma conversa com custo `cost.computed_usd` e contagens por estado, **When** a tela mostra o custo, **Then** ela exibe o valor em dólares das mensagens `computed` e, **à parte**, quantas respostas ficaram com custo desconhecido, indisponível ou local (sem custo), sem somar essas respostas como valor (obrigação (b), `dec-064`).
4. **Given** uma conversa respondida só por Ollama, **When** a tela mostra o custo, **Then** diz "local, sem custo" e nunca "US$ 0,00 calculado".
5. **Given** o provedor trocado no meio de uma conversa, **When** a pessoa lê as mensagens, **Then** cada resposta mostra o `provider` e o `model` que de fato a geraram.
6. **Given** uma resposta cujo `cost.status` é `unknown` ou `unavailable`, **When** a mensagem é exibida, **Then** o custo dela é "não calculado" com o motivo em português, e o total da conversa não muda.
7. **Given** uma conversa cujo custo acumulado já é alto, **When** a pessoa envia nova pergunta, **Then** o app não impõe nem sugere teto de custo, não bloqueia o envio por custo e não mostra estimativa de custo que a API não calculou.

---

### User Story 4 - Configurar a chave da Anthropic e aceitar o aviso do Princípio I (Priority: P4)

Antes de usar o Claude Haiku, a pessoa cola a chave da Anthropic nas Configurações e lê e aceita o aviso do que sai da máquina. O app guarda a chave com segurança, nunca a mostra, e o assistente remoto só fica pronto depois da chave e do aceite.

**Why this priority**: o Princípio I (Exceção A) só permite o LLM remoto depois da chave e do aviso aceito; sem esta história o provedor remoto não pode ser liberado.

**Independent Test**: do estado "sem chave e sem aceite", salvar uma chave, aceitar o aviso e ver `GET /v1/assistant/availability` passar a `ready` para o provedor remoto; remover a chave e ver o assistente voltar a indisponível.

**Acceptance Scenarios**:

1. **Given** nenhuma chave, **When** a pessoa abre a aba "Assistente" com o Claude Haiku escolhido, **Then** o app explica que falta a chave e leva às Configurações; nenhuma pergunta é enviada.
2. **Given** a tela de chave, **When** a pessoa informa a chave e salva, **Then** o app mostra só "chave guardada, terminando em `<suffix>`" e nunca o valor; a chave não aparece em nenhum campo, log, erro ou área de transferência depois de salva.
3. **Given** a chave guardada e o aviso não aceito, **When** a pessoa abre o aviso, **Then** o app exibe `leaves_machine` ("o que sai da máquina") e `stays_local` ("o que fica na máquina") exatamente como a API devolve, e o aceite chama `PUT /v1/assistant/notice-acceptance` com a `version` exibida.
4. **Given** o aviso aceito numa versão anterior à atual, **When** a API devolve `accepted: false` para a versão nova, **Then** o app pede novo aceite antes de liberar o Claude Haiku.
5. **Given** a chave removida, **When** a pessoa confirma a remoção, **Then** o Keychain e a API esquecem a chave e o Claude Haiku volta a "indisponível: falta a chave".
6. **Given** o Keychain indisponível, **When** a pessoa tenta salvar, **Then** o app mostra "Não foi possível guardar a chave com segurança." e nada é gravado em outro lugar.

---

### User Story 5 - Confirmar ou recusar ações propostas pelo assistente (Priority: P5)

Quando o assistente sugere uma ação (converter ou reprocessar um documento), a resposta mostra um cartão de proposta com os botões "Confirmar" e "Recusar". Nada executa sem a confirmação da pessoa.

**Why this priority**: ações de escrita só podem ocorrer com confirmação do usuário (spec da `chat-engine`); depende de a conversa e das respostas já funcionarem.

**Independent Test**: provocar uma proposta `convert`, confirmar e ver o job criado e acompanhado; provocar outra e recusar, conferindo que nenhum job existe.

**Acceptance Scenarios**:

1. **Given** o evento `proposal_created` ou o campo `proposals` de `message_final`, **When** o cartão é mostrado, **Then** ele traz o tipo (`convert` ou `reprocess`) em português, o `document_name`, o `engine` e o `reason`, este último como texto não confiável.
2. **Given** uma proposta `pending`, **When** a pessoa aciona "Confirmar", **Then** o app chama a rota de confirmação, mostra o estado `confirmed` e o status do `job` devolvido nessa resposta e não cria job novo se a pessoa aciona de novo (rota idempotente); o app não faz polling nem assina eventos ao vivo para atualizar o status depois disso.
3. **Given** a confirmação que terminou em `failed`, **When** a resposta chega, **Then** o cartão mostra a `failure.message` em português e nenhuma ação é refeita sozinha.
4. **Given** uma proposta `pending`, **When** a pessoa aciona "Recusar", **Then** o estado vira `declined` e nenhum job é criado.
5. **Given** uma conversa `read_only`, **When** a conversa é exibida, **Then** nenhum botão de confirmar existe (a API também recusa com 409 `invalid_transition`).
6. **Given** uma proposta `confirmed`, **When** a pessoa reabre a conversa, **Then** o cartão mostra o estado e o `job` relidos da API (campo `job` de `ActionProposal`, lido na hora pela API) e o link para acompanhar o documento na área de processamento do app, onde o andamento do job é acompanhado.

---

### User Story 6 - Gerir as conversas: listar, retomar e apagar (Priority: P6)

A pessoa vê a lista de conversas (recentes primeiro, com projeto, data e custo), retoma qualquer uma e pode apagá-las, uma de cada vez, depois de confirmar.

**Why this priority**: apagar conversas é obrigação (a) herdada da `chat-engine` (`dec-063`); a lista é pré-requisito da retomada.

**Independent Test**: criar três conversas, apagar uma com confirmação e conferir que as outras duas permanecem e que a apagada não volta após reiniciar o app.

**Acceptance Scenarios**:

1. **Given** várias conversas, **When** a aba abre, **Then** a lista mostra as conversas por `updated_at` decrescente, cada uma com o título (ou, se a conversa foi criada sem título, o nome do escopo e a data), o nome do escopo (ou "Todos os projetos") e o custo.
2. **Given** a lista filtrada por um projeto, **When** a pessoa escolhe o filtro, **Then** só as conversas daquele projeto aparecem.
3. **Given** uma conversa selecionada, **When** a pessoa aciona "Apagar conversa" e confirma no diálogo, **Then** o app chama `DELETE /v1/conversations/{id}`, remove a conversa da lista e mostra uma mensagem de que as mensagens, os trechos e as propostas dela foram apagados e de que os jobs já criados continuam.
4. **Given** uma conversa com geração ativa, **When** a pessoa tenta apagá-la, **Then** o app explica "cancele a resposta antes de apagar" (409 `conversation_busy`) e não apaga.
5. **Given** a pessoa cancela o diálogo de confirmação, **When** ele fecha, **Then** nada é apagado.
6. **Given** uma conversa de projeto arquivado, **When** a pessoa a abre, **Then** o histórico é legível, mas enviar pergunta fica desabilitado com a explicação (409 `project_archived`).

---

### User Story 7 - Visualizar PDFs dentro do app (Priority: P7)

O app ganha um visualizador de PDF local, que abre o arquivo na página pedida, permite navegar entre as páginas e dar zoom, e nunca envia o arquivo para fora da máquina.

**Why this priority**: sustenta a US2, mas pode ser entregue e testada sozinha com qualquer PDF do projeto; a licença da biblioteca é verificada no `plan` (Princípio II).

**Independent Test**: abrir um PDF de vários documentos de teste na página N e conferir página, zoom e navegação, com a rede bloqueada.

**Acceptance Scenarios**:

1. **Given** um PDF local, **When** o visualizador abre numa página N válida, **Then** mostra a página N e a navegação por teclado e por botões leva às outras páginas.
2. **Given** a página pedida maior que o número de páginas do arquivo, **When** o visualizador abre, **Then** abre na última página e informa o intervalo real, sem inventar conteúdo.
3. **Given** um arquivo ausente, corrompido ou protegido por senha, **When** a pessoa tenta abrir, **Then** o app mostra uma mensagem em português específica para o caso e permanece utilizável.
4. **Given** qualquer PDF aberto, **When** o visualizador carrega, **Then** nenhuma requisição de rede é feita e o arquivo não é copiado nem enviado.
5. **Given** um PDF com um link ou um recurso remoto embutido, **When** a pessoa o vê, **Then** o visualizador não carrega o recurso remoto nem abre o link automaticamente.

---

### User Story 8 - Saber o que sai da máquina e validar o guia com pessoas reais (Priority: P8)

O README diz com clareza o que sai da máquina em cada modo do assistente. O operador executa um teste de usabilidade com 5 pessoas reais e o texto final do aviso é aprovado por ele.

**Why this priority**: encerra obrigações herdadas da `llm-providers` (SC-007, CHK012, CHK028 e CHK078) e o requisito de transparência do Princípio I, mas depende de o fluxo completo existir.

**Independent Test**: ler o README e conferir que cada afirmação sobre saída de dados bate com o aviso aprovado e com a Constitution; executar o protocolo de teste e arquivar o registro.

**Acceptance Scenarios**:

1. **Given** o README atualizado, **When** uma pessoa lê a seção do assistente, **Then** vê que com Claude Haiku saem só a pergunta, o histórico e os trechos recuperados, que o arquivo original e o Markdown completo nunca saem, que com Ollama nada sai da máquina e que o visualizador de PDF é local.
2. **Given** o texto do aviso exibido pelo app, **When** o operador o aprova, **Then** o README usa a mesma redação, e a versão do aviso só muda se o texto mudar.
3. **Given** o protocolo de teste da seção "Protocolo do teste de usabilidade", **When** o operador o executa com 5 pessoas, **Then** o resultado de cada pessoa é registrado e o critério de SC-009 é calculado sobre esses registros.

---

### Edge Cases

- **Stack fora do ar** ao abrir a aba ou perguntar: a lista e o campo de pergunta ficam desabilitados com a mensagem do estado da infraestrutura e o atalho para o painel de infraestrutura; nada é perdido do rascunho.
- **Assistente indisponível** (503 `assistant_unavailable`; `GET /v1/assistant/availability` com `state = unavailable`): o app mostra a `message` da API em português e, para cada código de `missing` (`credential_not_delivered`, `notice_not_accepted`, `local_provider_not_ready`, `local_provider_unreachable_from_runtime`, `settings_unreadable`), o caminho para resolver; indisponível é estado, não erro.
- **Modelo local sem suporte a ferramentas**: a rota recusa (`assistant_unavailable`, `tools_not_supported`); o app orienta a escolher outro modelo nas Configurações.
- **Segunda pergunta durante uma geração** (409 `conversation_busy`): o app mantém o campo desabilitado e, se mesmo assim receber o 409, explica "aguarde ou pare a resposta".
- **Conexão com o app perdida no meio do streaming** ou fechamento do app durante a geração: a API grava a mensagem como interrompida; ao reabrir, a mensagem aparece como interrompida com o texto parcial, e o aviso `api_restarted` é mostrado quando vier.
- **Geração acima de 15 minutos** (FR-012): o app encerra a conexão ao fim do prazo de 900 s por geração, sem chamar `cancel`; a mensagem aparece como interrompida com o texto parcial, como na conexão perdida. O prazo não é cancelamento pedido pela pessoa e não depende de trocar de conversa ou de aba.
- **Resposta que termina em `error` ou `incomplete`** (`max_tokens`, `refusal`, `tool_round_limit`, `empty_response`, `internal_error`): a mensagem mostra a `error.message` em português; `incomplete` por limite de rodadas não é apresentada como falha do app.
- **Avisos do servidor** (`history_trimmed`, `partial_coverage`, `empty_index`, `search_failed`, `tool_result_truncated`, `citations_rejected`, `numbers_unverified`, `api_restarted`): cada um aparece na mensagem, com a `message` da API, independentemente do que o modelo escreveu.
- **Conteúdo hostil**: o texto do modelo, o `passage.text` e o `reason` podem trazer HTML, script, imagem remota, iframe ou link; nada disso é executado nem carregado, e nenhuma requisição de rede sai por causa deles.
- **Campos desconhecidos** nas respostas e eventos desconhecidos no SSE são ignorados sem erro.
- **Texto muito longo** na resposta ou muitas mensagens: a lista de mensagens pagina por `limit`/`offset` e a tela continua rolável e responsiva.
- **Várias conversas gerando ao mesmo tempo**: o app permite até 4 gerações simultâneas (FR-002) e, ao tentar a quinta, recusa localmente com a mensagem "Há respostas demais sendo geradas ao mesmo tempo. Aguarde uma terminar ou pare uma delas para fazer outra pergunta." (`generationLimit`; o teto protege o app e não é teto de custo); mostra o indicador de geração de cada uma na lista (`generating`) e o custo acumulado de cada uma; não há teto de custo (`dec-064`). Trocar de conversa ou de aba não cancela nenhuma delas: cada geração segue em segundo plano e a barra de status indica geração enquanto houver ao menos uma.
- **Fechamento do app com geração em segundo plano**: fechar o app encerra a conexão e a API grava a mensagem como interrompida (ver "Conexão com o app perdida"); o app não pede cancelamento ao fechar nem promete que a geração continua depois do fechamento.
- **Documento citado de projeto arquivado ou removido do disco**: o cartão continua mostrando o trecho; "Abrir PDF" some quando o arquivo não existe, sem erro.
- **PDF aberto e documento trocado**: ao abrir outro cartão, o painel do visualizador troca o documento e a página sem acumular arquivos abertos nem abrir outro painel.
- **PDF aberto e troca de conversa**: ao trocar de conversa, o painel do visualizador fecha ou continua apenas se o documento pertencer à conversa visível; a escolha entre as duas é do `plan`, e o painel nunca fica mostrando um documento sem relação com a conversa na tela.

## Requirements

### Functional Requirements

**Aba e navegação**

- **FR-001**: O app MUST ganhar a aba "Assistente" na faixa de ícones, na disposição estilo JetBrains já adotada (faixa de ícones, abas, painéis e barra de status), alcançável por teclado e com rótulo para leitor de tela.
- **FR-002**: A aba MUST mostrar a lista de conversas e a conversa selecionada (mensagens e campo de pergunta) e MUST manter a conversa selecionada, o rascunho e a posição de rolagem ao alternar para outra aba do app e voltar durante a sessão. Trocar de conversa ou de aba MUST NOT cancelar nem interromper uma resposta em andamento: o app mantém a conexão SSE aberta em segundo plano e continua acrescentando o texto recebido à conversa de origem. O app MUST limitar a 4 gerações simultâneas (`CHAT_MAX_CONCURRENT_GENERATIONS`, decisão do operador `dec-079`): o teto protege a memória e as conexões do próprio app, não é teto de custo (FR-022); a quinta pergunta é recusada localmente (`generationLimit`), sem abrir conexão, com a mensagem "Há respostas demais sendo geradas ao mesmo tempo. Aguarde uma terminar ou pare uma delas para fazer outra pergunta."
- **FR-003**: A barra de status MUST indicar, quando houver resposta em andamento em qualquer conversa (inclusive a que não está selecionada ou que está em outra aba), que o assistente está gerando, sem tirar o foco da aba atual, e MUST deixar de indicar quando a última geração terminar.

**Conversas e escopo**

- **FR-004**: O app MUST listar as conversas por `GET /v1/conversations`, por `updated_at` decrescente, com título (quando a conversa foi criada sem título, o nome do escopo e a data de criação no lugar do título), nome do escopo (`project_name`, ou "Todos os projetos" quando `project_id` é nulo), indicador de geração e custo, e MUST paginar por `limit`/`offset`.
- **FR-005**: O app MUST permitir criar uma conversa escolhendo o escopo entre um projeto ativo e "todos os projetos", e MUST criar sempre com `mode = full`; o escopo e o modo não podem ser alterados depois de criada (a API não oferece essa operação). O formulário de criação MUST oferecer um campo opcional de título: em branco, o app não envia `title`; preenchido, o app o valida antes de enviar (1 a 200 caracteres após remover espaços das pontas, limite do contrato `chat-http.md`) e explica o limite em português, sem chamar a API quando inválido.
- **FR-006**: O app MUST permitir filtrar a lista por projeto, usando o parâmetro `project_id` da listagem.
- **FR-007**: O app MUST permitir apagar uma conversa, uma de cada vez, só depois de confirmação explícita em diálogo, via `DELETE /v1/conversations/{id}`, informando que mensagens, trechos, citações e propostas serão apagados e que jobs já criados continuam (obrigação (a), `dec-063`); MUST NOT oferecer apagar em massa nem apagar automaticamente.
- **FR-008**: O app MUST tratar uma conversa de projeto arquivado como somente leitura no app: exibir o histórico e desabilitar o envio com a explicação do 409 `project_archived`.

**Perguntar, streaming e progresso**

- **FR-009**: O app MUST validar a pergunta antes de enviar (1 a 4000 caracteres após remover espaços das pontas, sem NUL e sem caractere de controle além de tabulação e quebra de linha) e MUST mostrar a explicação em português quando inválida, sem chamar a API.
- **FR-010**: O app MUST receber a resposta por `POST /v1/conversations/{id}/messages` em SSE e MUST acrescentar cada `text_delta` ao texto na ordem recebida, de modo que a pessoa veja o texto crescer enquanto a resposta ainda não terminou.
- **FR-011**: O app MUST mostrar o evento `tool_round` como indicação de progresso em português enquanto a resposta está em ferramentas (por exemplo, "Consultando o acervo, rodada N"), sem exibir argumentos nem resultados de ferramentas (o evento não os traz), e MUST remover a indicação ao receber `message_final` (obrigação (c), `dec-065`).
- **FR-012**: O app MUST permitir parar a geração (`POST .../cancel`) e MUST mostrar a mensagem resultante como interrompida, com o texto parcial. O cancelamento MUST ocorrer somente por ação explícita da pessoa ("Parar"), nunca por trocar de conversa ou de aba. O app MUST NOT chamar `cancel` por tempo: o único prazo é o teto de 15 minutos por geração (`CHAT_GENERATION_DEADLINE`, 900 s, decisão do operador `dec-079`), contra um fluxo que só envia `: keep-alive`; vencido o prazo, o app encerra a conexão sem `cancel`, e a mensagem segue como no caso de conexão perdida (interrompida, com o texto parcial).
- **FR-013**: O app MUST impedir uma segunda pergunta na mesma conversa enquanto há geração ativa e MUST mostrar uma explicação em português se a API responder 409 `conversation_busy`.
- **FR-014**: O app MUST tratar `message_final` como o estado definitivo da mensagem (`status`, `error`, `annotations`, `notices`, `cost`, `proposals`) e MUST ignorar campos e eventos desconhecidos.
- **FR-015**: O app MUST exibir, para cada `status` de mensagem (`generating`, `completed`, `interrupted`, `error`, `incomplete`), um estado visual distinto com mensagem em português, e MUST mostrar `error.message` quando houver.
- **FR-016**: O app MUST exibir cada aviso de `notices[]` na mensagem correspondente, com a `message` devolvida pela API.

**Provedor e disponibilidade**

- **FR-017**: O app MUST permitir escolher o provedor entre Claude Haiku (`anthropic`) e Ollama (`ollama`) gravando a escolha por `PUT /v1/assistant/settings`, e MUST mostrar o provedor e o modelo em uso na tela da conversa e em cada resposta (`provider`, `model`).
- **FR-018**: O app MUST oferecer o Ollama apenas quando o diagnóstico (`ollama_diagnose`) mostrar que ele está instalado; quando não instalado ou sem modelo, MUST mostrar a opção indisponível com o atalho para o guia das Configurações, sem baixar nem instalar nada.
- **FR-019**: O app MUST consultar `GET /v1/assistant/availability` e, quando `state = unavailable`, MUST mostrar a `message` e orientar a correção para cada código de `missing`, sem enviar pergunta.

**Custo**

- **FR-020**: O app MUST mostrar o custo acumulado da conversa a partir de `Conversation.cost`: o valor `computed_usd` das respostas calculadas e, à parte, as contagens `unknown_messages`, `unavailable_messages` e `local_zero_messages`, sem somar `unknown`, `unavailable` nem `local_zero` como valor (obrigação (b), `dec-064`).
- **FR-021**: O app MUST mostrar o custo de cada resposta (`cost.status` e `cost.amount_usd`), usando "não calculado" (com o motivo) para `unknown`/`unavailable` e "local, sem custo" para `local_zero`.
- **FR-022**: O app MUST NOT impor nem sugerir teto de custo, e MUST NOT estimar custo que a API não calculou.

**Citações e números**

- **FR-023**: O app MUST aplicar `annotations.citations` ao texto usando `start`/`end` em code points do `content`, sem alterar o texto recebido, e MUST mostrar para cada citação um cartão com `document_name`, `project_name`, página(s) e o `passage.text`.
- **FR-024**: O cartão MUST mostrar o trecho citado ao lado do texto da resposta (ou, com o PDF aberto, no painel do visualizador ao lado da conversa), para o usuário conferir (obrigação (d), `dec-066`), em português e com leitura por teclado.
- **FR-025**: O app MUST NOT apresentar `status = verified` como "fato confirmado": o rótulo MUST dizer que a referência aponta para um trecho recuperado nesta conversa e que a conferência do conteúdo é da pessoa (obrigação (d), `dec-066`).
- **FR-026**: Para `status = unverified` (`passage` nulo), o app MUST marcar a citação como não encontrada nos trechos da conversa, MUST NOT oferecer abrir PDF e MUST diferenciá-la visualmente das verificadas.
- **FR-027**: O app MUST exibir "página desconhecida" quando `page_kind = unknown` e MUST NOT inventar página; para `range`, MUST mostrar o intervalo `page_start`–`page_end`.
- **FR-028**: O app MUST sinalizar, no cartão, `outdated`, `document_absent` e `document_state` (`changed`, `absent`, `deleted`) com texto em português.
- **FR-029**: O app MUST marcar os numerais de `annotations.numbers` como "não conferido" (`unverified` e `passage_text_only`) e MUST NOT apresentar nenhum deles como conferido.

**Propostas de ação**

- **FR-030**: O app MUST mostrar cada `ActionProposal` como cartão com tipo (`convert`/`reprocess`), `document_name`, `engine`, `reason` e estado (`pending`, `confirmed`, `declined`, `failed`), em português.
- **FR-031**: O app MUST oferecer "Confirmar" e "Recusar" somente para propostas `pending` de conversas `full`, MUST chamar a rota correspondente só depois da ação explícita da pessoa e MUST NOT executar nenhuma proposta por conta própria.
- **FR-032**: O app MUST mostrar o resultado da confirmação (estado, `failure.message` quando `failed` e o `status` do `job`) e MUST tratar a confirmação repetida como idempotente, sem criar job novo. Depois da confirmação, o cartão MUST mostrar o status do `job` da resposta da confirmação, relê-lo ao reabrir a conversa (campo `job` de `ActionProposal`) e levar à área de processamento do app para o acompanhamento; o app MUST NOT fazer polling do job nem assinar eventos ao vivo da API de projetos por causa do cartão (sem ampliar o consumo da API), e o status exibido é o do momento da última leitura, rotulado como tal.

**Visualizador de PDF**

- **FR-033**: O app MUST ter um visualizador de PDF local, exibido num painel ao lado da conversa dentro da aba "Assistente" (não em nova aba nem em janela separada; o painel pode ser fechado e a disposição segue o estilo JetBrains do app), que abre o arquivo do documento citado (lido do disco, no caminho `path` do documento) na página indicada, com navegação entre páginas, zoom e atalhos de teclado.
- **FR-034**: O visualizador MUST funcionar sem rede, MUST NOT copiar nem enviar o arquivo, MUST NOT carregar recurso remoto nem abrir link embutido automaticamente e MUST abrir o arquivo somente para leitura.
- **FR-035**: O visualizador MUST tratar arquivo ausente, corrompido, protegido por senha e página fora do intervalo, com mensagem em português para cada caso, sem travar o app.
- **FR-036**: A biblioteca de renderização de PDF e cada dependência transitiva nova MUST ter licença permissiva (Constitution, Princípio II), verificada em fonte oficial no `plan`, e MUST NOT ser GPL, AGPL ou copyleft fraco além do nível de arquivo.

**Chave, aviso e Configurações**

- **FR-037**: O app MUST permitir informar, ver o estado (`present`, `suffix`) e remover a chave da Anthropic nas Configurações, por `assistant_key_save`/`assistant_key_status`/`assistant_key_remove`, e MUST NOT exibir, registrar, copiar para a área de transferência, nem repetir a chave depois de salva.
- **FR-038**: O app MUST exibir o aviso do Princípio I com `leaves_machine` e `stays_local` como a API devolve, MUST registrar o aceite por `PUT /v1/assistant/notice-acceptance` com a `version` exibida e MUST pedir novo aceite quando a versão mudar.
- **FR-039**: O app MUST NOT permitir perguntas ao Claude Haiku sem chave entregue e aviso aceito; sem chave e sem Ollama pronto, o assistente fica indisponível e o resto do app (conversão, índice e busca) continua funcionando.
- **FR-040**: O app MUST manter a escolha do modelo local e a porta do Ollama nas Configurações (`desktop-assistant.md`) e MUST oferecer, na aba "Assistente", atalho para essas telas.

**Segurança de exibição (conteúdo não confiável)**

- **FR-041**: O app MUST exibir o texto do assistente (`Message.content` e `text_delta`) como texto simples, preservando as quebras de linha, sem interpretar Markdown nem HTML (negrito, listas, títulos, tabelas e imagens do Markdown aparecem como os caracteres recebidos), e MUST exibir `passage.text` e `reason` também como texto simples; nada disso executa HTML nem script e MUST NOT carregar recurso remoto citado neles (imagem, link pré-carregado, iframe), pois isso enviaria conteúdo do acervo para fora da máquina (Princípio I; obrigação do consumidor, CE-SEC-07).
- **FR-042**: O app MUST NOT abrir automaticamente links vindos do texto do modelo; links aparecem como texto.
- **FR-043**: O app MUST NOT enviar o arquivo ou o Markdown completo de documento a nenhum serviço, e MUST NOT adicionar telemetria.

**Mensagens e erros**

- **FR-044**: Toda mensagem ao usuário (rótulos, estados, erros) MUST estar em português; erros da API MUST usar a `message` em português da API quando for um dos códigos do contrato e MUST mapear falhas de transporte (stack fora do ar, 401 `app_token_invalid`, 503 `assistant_not_configured`, 503 `database_unavailable`, 503 `index_test_scope`) para mensagens do catálogo do app.
- **FR-045**: O app MUST permanecer utilizável (outras abas e conversas) quando uma conversa falha, e MUST NOT perder o rascunho da pergunta em caso de erro.

**Acessibilidade**

- **FR-046**: Todos os controles da aba MUST ser alcançáveis por teclado com ordem de foco previsível e rótulo para leitor de tela; o anúncio de mudanças MUST ser feito em região `aria-live="polite"` no início e no fim da resposta e a cada rodada de ferramenta, e NOT a cada `text_delta`.

**README e documentação**

- **FR-047**: O `README.md` MUST ganhar uma seção sobre o assistente dizendo o que sai da máquina em cada modo (Claude Haiku: pergunta, histórico e trechos recuperados; Ollama: nada; arquivo original e Markdown completo: nunca; visualizador de PDF: local), com a mesma redação do aviso aprovado e sem contradizer a Constitution.

**Aprovação do aviso e teste de usabilidade (herdados da `llm-providers`)**

- **FR-048**: O texto final do aviso MUST ser aprovado pelo operador antes do fechamento da feature (CHK028); a aprovação é pendência humana registrada em "Pendências humanas", e MUST NOT ser presumida. Se o texto mudar, MUST subir `NOTICE_VERSION` (em `src/artigo2md/llm/notice.py`), sem mudar o mecanismo de aceite.
- **FR-049**: A feature MUST entregar o protocolo do teste de usabilidade (seção "Protocolo do teste de usabilidade") e o modelo do registro de resultados; a execução com 5 pessoas reais é do operador e MUST NOT ser simulada nem estimada pelo agente (SC-007 da `llm-providers`, CHK012, CHK078).
- **FR-050**: A lista de conversas MUST marcar em texto ("externa") as conversas que trazem `gateway_token_id` (acesso externo pelo gateway), com o rótulo do token quando ele puder ser resolvido pela listagem de tokens e sem inventar rótulo quando não puder; MUST oferecer o filtro por origem (todas as origens, só do app, só externas, por token) e, ao ativar um filtro diferente de "todas", carregar as páginas restantes da lista, mostrando em texto o andamento e, se a carga falhar, que o resultado é parcial (fonte: `docs/specs/desktop-sharing/spec.md`, FR-028 e FR-029). [reconciled:added 2026-12-10 evidence=desktop/src/components/ConversationList.svelte:86]

### Key Entities

- **Conversa**: conversa persistida na API, com título, escopo (um projeto ou todos), modo (`full` no app), datas, indicador de geração e custo por estado; lida e apagada pelo app, nunca editada.
- **Mensagem**: pergunta (`user`) ou resposta (`assistant`) com texto, estado, erro, provedor, modelo, custo, anotações, avisos e propostas; o texto do assistente é conteúdo não confiável.
- **Citação**: referência numerada no texto da resposta, com posição, estado (`verified`/`unverified`) e o trecho recuperado (documento, página(s), texto, situação do documento).
- **Cartão de citação**: visão da citação na tela, com o trecho ao lado e a ação "Abrir PDF".
- **Proposta de ação**: sugestão do assistente de converter ou reprocessar um documento, que só vira job com a confirmação da pessoa.
- **Aviso do Princípio I**: texto versionado do que sai e do que fica na máquina, com aceite por versão.
- **Chave da Anthropic**: credencial do usuário, guardada no Keychain; só presença e final são conhecidos pela interface.
- **Registro do teste de usabilidade**: resultado de cada participante do protocolo (ver abaixo), sem dado pessoal.

## Protocolo do teste de usabilidade (herdado da `llm-providers`: SC-007, CHK012, CHK078)

Responsável: o operador. Participantes: 5 pessoas reais, não técnicas, que nunca usaram o guia (fonte da definição de público: `docs/specs/llm-providers/spec.md`, SC-007; decisão do operador de 2026-12-03 em `docs/specs/llm-providers/closing.md`, CHK012). O teste usa o fluxo completo do chat, com o app instalado e o Ollama **não instalado** no computador do teste.

1. **Preparação**: Mac com o app e a stack no ar, sem Ollama, com um projeto de documentos de teste já indexado. O operador não explica nada além do enunciado: "Deixe o assistente pronto e faça uma pergunta sobre os documentos."
2. **Parte 1 (conta para SC-009)**: a pessoa parte de "Ollama não instalado" e deve chegar a "pronto" (diagnóstico `ready` e disponibilidade `ready` com o Ollama escolhido) usando **só o guia do app**, sem pedir ajuda a outra pessoa nem buscar em outra fonte. O operador observa em silêncio e só interfere para registrar, nunca para ajudar.
3. **Parte 2 (observada e registrada, não conta para SC-009)**: com o assistente pronto, a pessoa faz uma pergunta, abre um cartão de citação e confirma ou recusa uma proposta de ação.
4. **Registro por participante** (modelo entregue em `docs/specs/desktop-chat/usability-test.md`, preenchido pelo operador): identificador anônimo (P1 a P5), chegou a "pronto" sim/não, tempo em minutos, passo do guia em que travou (se travou), pediu ajuda sim/não, trechos do guia que confundiram (CHK078), dificuldades na parte 2 e observação livre. Nenhum nome, e-mail ou dado pessoal é registrado.
5. **Critério**: aprovado quando pelo menos 4 das 5 pessoas chegam a "pronto" na primeira tentativa, só com o guia. Se menos de 4, o resultado é registrado, os trechos do guia que travaram viram melhorias (nova feature ou tarefa) e o teste é repetido com 5 pessoas novas.

## Pendências humanas (o agente não decide)

- **Aprovação do texto final do aviso** (CHK028): o operador aprova o texto exibido pelo app e usado no README; sem aprovação a feature não fecha (FR-048).
  - **APROVADO pelo operador em 2026-12-08**: o texto do aviso fica como está (`NOTICE_VERSION = 1`, `src/artigo2md/llm/notice.py`), sem mudança de redação e sem subir `NOTICE_VERSION`. O README (FR-047) MUST usar a mesma redação.
- **Execução do teste de usabilidade com 5 pessoas** (CHK012, CHK078): o operador executa o protocolo e preenche o registro (FR-049).
- **Conferência manual contra os provedores reais** (Claude Haiku com chave real e Ollama real): por conferência do operador, como nas features anteriores; os testes automatizados usam servidores falsos.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Numa conversa nova com o assistente pronto, o primeiro texto da resposta aparece na tela em até 1 segundo depois de o app recebê-lo da API, e o texto cresce a cada pedaço recebido até o fim `[PROPOSTA — a validar no plan]`.
- **SC-002**: Em 100% das respostas com `tool_round`, a tela mostra a indicação de progresso enquanto a resposta não terminou e a remove no `message_final` (obrigação (c), `dec-065`), verificado por teste automatizado.
- **SC-003**: Em 100% das citações `verified` de um lote de teste, "Abrir PDF" abre o documento correto na página `page_start` (ou na primeira página quando `page_kind = unknown`) em até 2 segundos para um PDF de até 50 páginas `[PROPOSTA — a validar no plan]`.
- **SC-004**: Em 100% dos cartões de citação, o trecho citado aparece ao lado e nenhum cartão, texto ou ícone usa "confirmado" ou "fato" para uma citação `verified`; em 100% dos numerais de `annotations.numbers`, a marca é "não conferido" (obrigação (d), `dec-066`), verificado por teste automatizado que inspeciona o texto exibido.
- **SC-005**: Em 100% das conversas, o total mostrado é igual a `cost.computed_usd` e as respostas `unknown`, `unavailable` e `local_zero` aparecem em contagens separadas, nunca no valor (obrigação (b), `dec-064`).
- **SC-006**: Apagar uma conversa exige confirmação em 100% dos casos e, depois de confirmada, a conversa e suas mensagens não aparecem mais na lista nem após reiniciar o app (obrigação (a), `dec-063`).
- **SC-007**: Com texto do modelo, `passage.text` e `reason` contendo HTML, script, imagem remota, iframe e link, em 100% dos casos nada é executado e nenhuma requisição de rede é feita pelo app por causa deles, verificado com guarda de rede nos testes.
- **SC-008**: A chave da Anthropic não aparece em nenhuma tela, log, erro ou área de transferência depois de salva, verificado por teste que procura o valor da chave em tudo o que o app emite.
- **SC-009**: O teste de usabilidade com 5 pessoas reais (protocolo acima) tem pelo menos 4 de 5 pessoas chegando a "pronto" só com o guia, na primeira tentativa (SC-007 da `llm-providers`); resultado registrado pelo operador.
- **SC-010**: Confirmar uma proposta cria no máximo um job, mesmo com cliques repetidos, e recusar não cria nenhum, verificado por teste contra a API em stack isolada.
- **SC-011**: O visualizador abre PDFs de teste sem nenhuma requisição de rede e a licença da biblioteca de PDF e das dependências transitivas novas está registrada no `plan` com a fonte oficial (Princípio II).
- **SC-012**: O README descreve o que sai e o que não sai da máquina com a mesma redação do aviso aprovado; uma revisão linha a linha não encontra afirmação que contradiga a Constitution (Princípio I) nem o aviso.

## Delta Requirements

**Skip**: feature puramente nova (aba, visualizador e telas de chave e aviso; nenhum comportamento ativo é alterado, o corpus `docs/specs/current/` não existe) — feature-00c, 2026-12-08
