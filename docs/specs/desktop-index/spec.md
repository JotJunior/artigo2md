# Feature Specification: Índice do acervo no app desktop (desktop-index)

**Feature**: `desktop-index`
**Created**: 2026-12-10
**Status**: Draft

> **Origem**: item 17 do roadmap do ciclo 2 (fonte: `docs/roadmap.md`, tabela "Ordem sugerida" e seção "17. desktop-index"), com base no briefing 2.1 e na constitution 2.0.0 (fonte: `docs/briefing.md`) (fonte: `docs/constitution.md`). Depende de `document-index` (API do índice, worker de embeddings e contratos), de `desktop-stack-control` (painel de infraestrutura, pool de workers de conversão, lista da primeira execução) e de `desktop-projects` (detalhe do projeto e documentos).
> **Escopo**: levar o índice do acervo para o app. No painel de infraestrutura, o worker de embeddings (`artigo2md embed-worker`) aparece ao lado do pool de conversão, com estado e ações de iniciar e parar, e com um passo explícito para preparar os modelos de embeddings e de reordenação. No projeto, o app mostra o status honesto do índice e oferece indexar, seguindo o fluxo que a API já expõe: amostra, confirmação da carga completa, tentar de novo os que falharam e ligar ou desligar a indexação automática dos documentos novos.
> **Efeitos sobre features anteriores**: (1) o painel de `desktop-stack-control` ganha uma linha para o worker de embeddings e a lista da primeira execução ganha uma etapa de modelos de indexação; (2) `document-index` excluiu a tela do app do seu escopo (fonte: `docs/specs/document-index/spec.md`, linha 9); esta feature a entrega, sem alterar rota, mensagem de erro nem contrato dele.
> **Fora de escopo**: busca no acervo e qualquer uso do resultado dela (`POST /v1/projects/{id}/search`); limpar o índice (`DELETE /v1/projects/{id}/index`), reconstruí-lo (`POST /v1/projects/{id}/index/rebuild`) e a trava contra remoção em massa; indexar um único documento (`POST /v1/documents/{id}/index`); escolher à mão os documentos da amostra; cancelar um pedido de indexação em andamento (a API não expõe rota para isso); reprocessar documentos não aptos (cabe a `desktop-processing`); mudar modelos, rotas, mensagens de erro ou a fila do `document-index`; instalar o extra de dependências do worker de embeddings em nome da pessoa; Windows e Linux.
> **Regra de veracidade (Constitution V)**: rotas, campos, estados e códigos de erro da API só aparecem aqui quando vêm de `docs/specs/document-index/contracts/http-index.md` ou do código em `src/artigo2md/api/`; o comportamento do worker de embeddings vem de `src/artigo2md/cli.py` e `src/artigo2md/embedding/`. Tudo o que o app precisaria e esses contratos **não** expõem está na seção "Lacunas conhecidas" e não é inventado.
> **Decisões de infraestrutura**: N/A (o app é local e monousuário; sem agendamento, rotação de chaves, refresh de token, multi-réplica nem backup próprio; a idempotência dos pedidos de indexação é da API, ver "Contratos consumidos").

## Clarifications

### Session 2026-12-10

- Q: Como o app sabe se os modelos de indexação estão no cache local, se o `embed-worker` só tem `--download-models` e nenhum verbo de consulta? → A: Opção A. O app guarda o registro do último download concluído com sucesso (código de saída 0 e linha de conclusão), trata a etapa como pendente sem registro e não confere o cache; a CLI do `document-index` não muda (fora de escopo). Se o worker recusar iniciar por modelos indisponíveis (saída 1), o app descarta o registro e volta a etapa a pendente (dec-009).
- Q: O que o app faz quando o worker de embeddings que ele gerencia não está em execução e a pessoa pede indexar? → A: Opção B. O app avisa que não há como confirmar consumidor da fila, pede confirmação explícita ("Indexar mesmo assim") para amostra, nova tentativa e carga completa, e segue se confirmada; sem aviso com o worker do app em execução. Preserva quem executa o worker por fora (dec-010).

## Contratos consumidos

Fonte única: `docs/specs/document-index/contracts/http-index.md` (todas as rotas abaixo estão marcadas `Implementada` nele). Nada fora desta tabela pode ser chamado por esta feature.

| Necessidade | Rota | Fatos citados da fonte |
|-------------|------|------------------------|
| Status do índice | `GET /v1/projects/{project_id}/index` | `embedding_model {name, revision, dimension}`; `counts {total, eligible, indexed, failed, pending, in_progress, outdated, not_eligible, absent}` com `eligible = indexed + failed + pending + in_progress + outdated` e `total = eligible + not_eligible + absent`; `searchable_chunks`; `auto_index`; `full_load_confirmed_at` (ou `null`); `current_request {id, kind, done, total}` (ou `null`), `kind` ∈ `sample, full_load, document, retry, auto, rebuild` |
| Documentos por estado | `GET /v1/projects/{project_id}/index/documents?limit&offset&state` | `limit` 1–500 (padrão 100), `offset` ≥ 0, `state` ∈ `indexed, failed, pending, in_progress, outdated, not_eligible, absent`; item `{document_id, path, state, reason, message, attempts, failed_at, indexed_job_id, chunk_count}`; `message` em português, fixo; `reason` ∈ `no_result, no_page_map, page_map_unavailable` só em `not_eligible` |
| Amostra proposta | `GET /v1/projects/{project_id}/index/sample-proposal` | `{document_ids, size, eligible, is_full_load}`; `is_full_load = true` quando `eligible <= size` |
| Pedir a amostra | `POST /v1/projects/{project_id}/index/sample` | corpo opcional (ausente = a proposta); 202 `{request_id, kind, document_count, is_full_load}`; com `is_full_load = true` a carga completa fica confirmada pelo próprio pedido; amostra em curso → 409 `invalid_transition`; amostra concluída → aceita e substitui a corrente |
| Resultado da amostra | `GET /v1/projects/{project_id}/index/sample` | `{request_id, finished, documents, indexed, failed, failure_rate, measured {seconds, bytes, chunks}, full_load_estimate {label, documents, seconds, bytes}}`; 404 sem amostra pedida; amostra em curso devolve 200 com `finished = false` |
| Confirmar a carga completa | `POST /v1/projects/{project_id}/index/full-load` | corpo `{"confirm": true, "sample_request_id": int}`; 202 `{request_id, kind, document_count}`; só documentos aptos fora da amostra; idempotente depois de confirmada; sem amostra concluída → 409 `index_sample_required`; `sample_request_id` que não é a amostra corrente → 422 `validation_failed` |
| Tentar de novo | `POST /v1/projects/{project_id}/index/retry` | corpo opcional `{"document_ids": [int]}` (ausente = todos os `failed`; até 100 ids); 202 `{request_id, document_count}`; idempotente com pedido equivalente em curso; sem `failed` e sem ids → 409 `invalid_transition` |
| Indexação automática | `PATCH /v1/projects/{project_id}/index/settings` | corpo `{"auto_index": bool}` (booleano literal); 200 com o mesmo objeto de `GET /index`; só tem efeito depois da carga completa confirmada |
| Erros relevantes | envelope `{"error": {"code", "message"}}` | `project_archived` 409, `index_sample_required` 409, `invalid_transition` 409, `validation_failed` 422 (inclui `sample_request_id` que não é a amostra corrente no full-load), `not_found` 404, `index_queue_unavailable` 503, `index_test_scope` 503, `database_unavailable` 503 |

**Worker de embeddings** (fonte: `src/artigo2md/cli.py`, `cmd_embed_worker`, e `src/artigo2md/embedding/`): `artigo2md embed-worker` consome a fila local e carrega os modelos só do cache local, sem rede; exige o extra `embeddings` do ambiente (sem ele, código de saída 3 e a mensagem "O worker de embeddings precisa das dependências de indexação. Instale com: uv sync --extra embeddings"); códigos de saída próprios para credenciais recusadas (4) e topologia incompatível (5); com modelos ausentes, adulterados ou fora do registro de integridade ele recusa iniciar com mensagem em português e código 1. `artigo2md embed-worker --download-models` baixa e confere os dois modelos na revisão fixada, é o único caminho que acessa a rede, imprime linhas fixas em português (uma ao iniciar cada modelo, uma ao conferi-lo, uma ao concluir) e termina; recusa `HF_ENDPOINT` diferente do padrão e modo offline ligado (código 2) e classifica falhas em sem internet, disco cheio, interrompido e outra.

## Lacunas conhecidas

Tudo o que o app precisaria e as fontes acima **não** expõem. O app não inventa substituto: mostra "indisponível" ou pede decisão.

- **Presença do worker de embeddings**: a API não informa se há um worker consumindo a fila de indexação. O app só sabe o estado do worker que ele mesmo iniciou.
- **Estado dos modelos de indexação no cache**: o `embed-worker` não tem verbo de consulta de estado (diferente de `artigo2md models status --json`, dos modelos de conversão), e esta feature não o acrescenta (FR-034). O app não confere o cache: guarda só o registro do último download concluído com sucesso. Consequência: com o cache apagado por fora do app, a etapa pode continuar "preparados" até o worker recusar iniciar (saída 1), quando o app a devolve a "pendente". Ver FR-013.
- **Progresso do download dos modelos**: `--download-models` não emite percentual nem eventos estruturados, só as linhas fixas descritas acima.
- **Eventos ao vivo do índice**: não há fluxo de eventos para o índice; o progresso só se obtém consultando `GET /index`.
- **Cancelar uma indexação em andamento**: não há rota.

## User Scenarios & Testing

### User Story 1 - Ver o status honesto do índice de um projeto (Priority: P1)

Dentro de um projeto, a pessoa vê quantos documentos são aptos para indexar, quantos já estão indexados, quantos falharam e quantos estão fora do índice, e entende por quê. O número nunca é otimista: documento em andamento não conta como indexado, e um índice vazio é dito como vazio.

**Why this priority**: Sem índice, o assistente não tem o que citar, e a lição registrada no projeto Biblioteca é o assistente no ar com zero documentos indexados sem que ninguém percebesse (fonte: `docs/roadmap.md`, justificativa do item 17). Sozinha, esta story já entrega valor: troca "será que indexou?" por um quadro verdadeiro.

**Independent Test**: Com a API no ar, abrir projetos em situações diferentes (sem índice, com amostra concluída, com falhos, com documentos não aptos, arquivado) e conferir cada número da tela contra a resposta de `GET /index`.

**Acceptance Scenarios**:

1. **Given** um projeto com documentos convertidos e nenhum indexado, **When** a pessoa abre a seção "Índice" do projeto, **Then** a tela diz "nenhum documento indexado", mostra quantos são aptos e que há zero trechos pesquisáveis, e não exibe nenhuma porcentagem de conclusão (cobre FR-016, FR-017)
2. **Given** um projeto com contagens variadas, **When** a seção é exibida, **Then** aptos, indexados, falhos, pendentes, em andamento, desatualizados, não aptos e ausentes aparecem com os mesmos valores da resposta da API, e a soma dos aptos confere com a regra `eligible = indexed + failed + pending + in_progress + outdated` (cobre FR-016)
3. **Given** um documento com indexação em andamento, **When** a seção é exibida, **Then** ele é contado como "em andamento" e nunca como "indexado" (cobre FR-017)
4. **Given** documentos não aptos, **When** a pessoa os lista, **Then** cada um mostra o motivo em português fornecido pela API ("precisa ser reprocessado" ou "ainda não tem conversão concluída") e não é somado aos aptos (cobre FR-017, FR-019)
5. **Given** um índice com pedido em curso, **When** a seção está aberta, **Then** ela mostra o tipo do pedido e `done` de `total`, e se atualiza sozinha em até 5 segundos depois de a API mudar (cobre FR-018)
6. **Given** documentos com falha, **When** a pessoa abre a lista de falhos, **Then** vê o caminho, a mensagem em português, o número de tentativas e quando falhou, com paginação (cobre FR-019)
7. **Given** um projeto arquivado, **When** a seção é exibida, **Then** o status continua legível e todas as ações de indexação aparecem desabilitadas com a explicação "o projeto está arquivado" (cobre FR-020)
8. **Given** a API fora do ar, com o banco indisponível ou marcada como índice de teste, **When** a seção é aberta, **Then** a mensagem em português da API é mostrada, sem números inventados e sem travar o resto do projeto (cobre FR-021)

---

### User Story 2 - Controlar o worker de embeddings no painel de infraestrutura (Priority: P1)

Na entrada "Infraestrutura", a pessoa vê o worker de embeddings ao lado do pool de conversão, com o estado dele, e o inicia ou para com um clique, sem abrir terminal.

**Why this priority**: Sem o worker de embeddings, nenhum lote de indexação é processado e as runs terminam em `batch_timeout`; hoje nem a stack nem o app o iniciam (fonte: `docs/roadmap.md`, justificativa do item 17).

**Independent Test**: Com a stack no ar e os modelos já preparados, iniciar o worker e conferir "em execução"; pará-lo e conferir que nenhum processo sobra; derrubá-lo por fora e conferir "parado de forma inesperada".

**Acceptance Scenarios**:

1. **Given** o painel de infraestrutura, **When** a pessoa o abre, **Then** vê a linha "Worker de embeddings" ao lado do pool de conversão, com um estado em português (parado, iniciando, em execução ou parado de forma inesperada) e a hora da última verificação (cobre FR-001)
2. **Given** a stack no ar, os modelos de indexação preparados e as dependências presentes, **When** a pessoa aciona "Iniciar worker de embeddings", **Then** o worker inicia como processo auxiliar do app e o painel o mostra em execução (cobre FR-002)
3. **Given** a stack parada, **When** a pessoa aciona "Iniciar worker de embeddings", **Then** o app recusa, orienta a iniciar a infraestrutura antes e não executa nada (cobre FR-002)
4. **Given** os modelos de indexação não preparados, **When** a pessoa aciona "Iniciar worker de embeddings", **Then** o app recusa informando em português que os modelos ainda não foram preparados e leva ao passo "Preparar modelos", sem iniciar processo e sem baixar nada (cobre FR-002, FR-014)
5. **Given** o ambiente do repositório sem o extra de dependências de indexação, **When** o worker tenta iniciar, **Then** o painel mostra, em português, que faltam as dependências de indexação e o comando `uv sync --extra embeddings` como texto para copiar, sem instalar nada (cobre FR-008)
6. **Given** o worker em execução, **When** a pessoa aciona "Iniciar worker de embeddings" de novo, **Then** nenhum segundo worker é iniciado e o app informa que já está em execução (cobre FR-002, FR-007)
7. **Given** o worker em execução, **When** a pessoa aciona "Parar worker de embeddings", **Then** o app o encerra com calma, esgotado o prazo força o encerramento e, ao final, nenhum processo do worker nem filho de inferência continua ativo (cobre FR-003)
8. **Given** o worker que termina por conta própria (dependências ausentes, credenciais recusadas, topologia incompatível, modelos indisponíveis), **When** o app percebe, **Then** o painel mostra "parado de forma inesperada" com o motivo em português traduzido do código de saída, sem reiniciar sozinho em laço, e oferece "Reiniciar" (cobre FR-004)
9. **Given** o worker em execução, **When** a pessoa abre os detalhes, **Then** vê as últimas 200 mensagens dele (ou menos, se houver menos) em português, incluindo o aviso de pouca memória livre quando houver, sem nenhuma credencial (cobre FR-005, FR-009)
10. **Given** o app fechado à força com o worker ativo, **When** o app abre de novo, **Then** ele detecta o worker deixado pela sessão anterior e oferece parar ou continuar usando, sem iniciar outro (cobre FR-007)
11. **Given** o worker em execução e a pessoa fechando o app, **When** o app encerra, **Then** o worker é parado junto com o pool de conversão, dentro do mesmo teto de fechamento, e a stack continua no ar (cobre FR-006)
12. **Given** o worker de embeddings parado e todo o resto saudável, **When** a pessoa olha o indicador resumido na barra lateral, **Then** o indicador não passa a "parcial" por causa dele (cobre FR-001)

---

### User Story 3 - Preparar os modelos de indexação com um passo explícito (Priority: P1)

Antes do primeiro uso, a pessoa vê que os modelos de embeddings e de reordenação ainda não foram baixados, entende que é o único momento em que o worker precisa da internet, confirma e acompanha o download até o fim.

**Why this priority**: O worker de embeddings só lê o cache local e recusa iniciar sem os modelos; sem este passo a pessoa teria de rodar `--download-models` no terminal. A mesma lição vale para os modelos de conversão (fonte: `docs/specs/desktop-stack-control/spec.md`, US6).

**Independent Test**: Numa máquina sem os modelos de indexação, acionar "Preparar modelos de indexação", confirmar, acompanhar até "concluído", reiniciar o app e conferir que nenhum download é pedido de novo.

**Acceptance Scenarios**:

1. **Given** os modelos de indexação ausentes, **When** a pessoa vê a lista da primeira execução, **Then** ela mostra a etapa "modelos de indexação" (embeddings e reordenação) com estado "pendente", ao lado das etapas existentes (cobre FR-010, FR-013)
2. **Given** a etapa pendente, **When** a pessoa aciona "Preparar modelos de indexação", **Then** o app informa em português que a internet é necessária só nesta etapa, o tamanho aproximado, onde os arquivos ficam e pede confirmação explícita; sem confirmação nada é baixado (cobre FR-010, FR-014)
3. **Given** a confirmação dada, **When** o download corre, **Then** a tela mostra qual dos dois modelos está sendo baixado, qual já foi conferido e a hora da última mensagem do processo, sem percentual inventado, e a janela continua respondendo a cliques (cobre FR-011, FR-012)
4. **Given** menos espaço livre em disco do que o registro dos modelos exige, **When** a pessoa vai confirmar, **Then** o app avisa quanto falta e não inicia o download (cobre FR-015)
5. **Given** internet indisponível, disco cheio ou download interrompido, **When** o processo falha, **Then** o app mostra o motivo em português, mantém a etapa como "falhou" e oferece "Tentar de novo", e o que já foi baixado é reaproveitado pelo próprio comando (cobre FR-011)
6. **Given** a variável `HF_ENDPOINT` apontando para outro endereço ou o modo offline ligado no ambiente do app, **When** o download é pedido, **Then** o app mostra a recusa em português do comando e não tenta contornar (cobre FR-011)
7. **Given** o download concluído com sucesso, **When** a pessoa inicia o app nas vezes seguintes, **Then** nenhum download é pedido nem feito e o worker de embeddings inicia sem acesso à rede (cobre FR-010, FR-013)
8. **Given** o app fechado no meio do download, **When** ele abre de novo, **Then** a etapa não aparece como concluída e "Preparar modelos de indexação" é oferecido de novo (cobre FR-013)

---

### User Story 4 - Indexar uma amostra e conferir o resultado (Priority: P1)

Num projeto sem índice, a pessoa aciona "Indexar", o app começa por uma amostra pequena, mostra o andamento e, no fim, mostra quantos documentos deram certo, quantos falharam e uma estimativa, rotulada como estimativa, da carga completa.

**Why this priority**: A amostra é o primeiro passo obrigatório do fluxo da API (a carga completa só é aceita depois dela, `index_sample_required`) e é onde problemas aparecem cedo e barato.

**Independent Test**: Com a infraestrutura e o worker de embeddings no ar, indexar a amostra de um projeto com mais de 5 aptos e conferir andamento e resultado contra `GET /index` e `GET /index/sample`; repetir com um projeto de 5 aptos ou menos.

**Acceptance Scenarios**:

1. **Given** um projeto com mais aptos do que o tamanho da amostra e nenhum índice, **When** a pessoa aciona "Indexar", **Then** o app informa que será indexada uma amostra de `size` documentos entre `eligible` aptos e só depois dispara o pedido de amostra com a proposta da API (cobre FR-023)
2. **Given** a amostra em andamento, **When** a seção está aberta, **Then** mostra o andamento (`done` de `total`) e não oferece a carga completa (cobre FR-018, FR-026)
3. **Given** a amostra concluída, **When** a seção é exibida, **Then** mostra documentos, indexados, falhos, taxa de falha, tempo e trechos medidos e a estimativa da carga completa com o rótulo devolvido pela API, apresentada como estimativa e nunca como garantia (cobre FR-025)
4. **Given** um projeto com 5 aptos ou menos (`is_full_load = true`), **When** a pessoa aciona "Indexar", **Then** o app explica que todos os aptos serão indexados porque o projeto é pequeno, não exibe o passo de confirmação da carga completa e, ao terminar, mostra o índice como completo (cobre FR-024)
5. **Given** uma amostra já em curso, **When** a pessoa aciona "Indexar" de novo (por exemplo, em outra janela), **Then** o app mostra a recusa da API em português e continua acompanhando a amostra existente (cobre FR-027, FR-031)
6. **Given** um projeto sem nenhum documento apto, **When** a seção é exibida, **Then** a ação de indexar fica desabilitada com a explicação de que não há documentos aptos e de que os não aptos precisam ser reprocessados (cobre FR-027)
7. **Given** o worker de embeddings que o app iniciou parado, **When** a pessoa aciona "Indexar", **Then** o app avisa que não há como confirmar consumidor da fila, pede "Indexar mesmo assim" e só envia o pedido se a pessoa confirmar (cobre FR-022)
8. **Given** a fila de indexação indisponível, **When** o pedido é feito, **Then** o app mostra a mensagem da API e orienta a iniciar a infraestrutura (cobre FR-031)

---

### User Story 5 - Confirmar a carga completa conscientemente (Priority: P2)

Com a amostra concluída e conferida, a pessoa decide indexar o restante. O app pede confirmação explícita mostrando o que a amostra mediu e o que a estimativa diz, e só então dispara a carga completa.

**Why this priority**: É o que leva o índice de "amostra" a "acervo todo", mas depende da amostra (US4), por isso P2.

**Independent Test**: Com uma amostra concluída, abrir a confirmação, cancelar (nada é indexado além da amostra), abrir de novo, confirmar e conferir o andamento e a contagem final.

**Acceptance Scenarios**:

1. **Given** a amostra concluída e a carga completa não confirmada, **When** a seção é exibida, **Then** a ação "Indexar o restante" aparece com o resumo da amostra e a estimativa rotulada (cobre FR-026, FR-025)
2. **Given** a pessoa abrindo a confirmação, **When** ela cancela ou fecha o diálogo, **Then** nenhum pedido é enviado e nenhum documento fora da amostra é indexado (cobre FR-026)
3. **Given** a confirmação dada, **When** o app dispara a carga completa, **Then** envia a confirmação literal junto com o `request_id` da amostra corrente e mostra o andamento do pedido `full_load` (cobre FR-026, FR-018)
4. **Given** a carga completa já confirmada, **When** a pessoa aciona a ação de novo (ou outra janela já a confirmou), **Then** o app mostra o pedido existente, sem criar outro (cobre FR-026)
5. **Given** a amostra com taxa de falha alta, **When** a pessoa abre a confirmação, **Then** a taxa e os documentos falhos aparecem em destaque antes do botão de confirmar, e a decisão continua sendo da pessoa (cobre FR-028)
6. **Given** uma amostra substituída por outra entre a abertura e a confirmação, **When** a API recusa a confirmação por `sample_request_id` diferente da corrente, **Then** (422 `validation_failed`, não 409) o app recarrega o resultado da amostra, informa o que mudou em português e pede nova confirmação (cobre FR-026, FR-027, FR-031)
7. **Given** a carga completa em andamento, **When** a pessoa abre a lista de documentos, **Then** consegue filtrá-los por estado e ver quais já foram indexados (cobre FR-019)

---

### User Story 6 - Tentar de novo os documentos que falharam (Priority: P2)

Quando documentos falham (por exemplo, por Markdown ilegível ou por fila indisponível), a pessoa vê o motivo de cada um em português e pede uma nova tentativa para todos ou para os que escolher.

**Why this priority**: Falhas são esperadas e o fluxo da API prevê nova tentativa isolada por documento; sem isso a pessoa teria de repetir tudo. Depende de haver índice (US4), por isso P2.

**Independent Test**: Com um projeto que tem documentos `failed`, acionar "Tentar de novo os que falharam" e conferir que só eles ganham nova tentativa e que a falha de um não impede os demais.

**Acceptance Scenarios**:

1. **Given** documentos `failed`, **When** a seção é exibida, **Then** a ação "Tentar de novo os que falharam" mostra a quantidade de falhos (cobre FR-029)
2. **Given** a ação sobre todos os falhos, **When** a pessoa a aciona, **Then** o app envia o pedido sem lista de documentos e mostra o andamento do pedido `retry` com `document_count` devolvido pela API (cobre FR-029, FR-018)
3. **Given** a lista de falhos, **When** a pessoa seleciona alguns documentos e aciona a nova tentativa, **Then** o app envia só os selecionados, até 100 por pedido, e recusa seleção maior com orientação para usar "todos" (cobre FR-029)
4. **Given** uma nova tentativa já em curso para o mesmo conjunto, **When** a pessoa a aciona de novo, **Then** o app mostra o pedido existente, sem duplicar (cobre FR-029)
5. **Given** documentos que falharam de novo, **When** a nova tentativa termina, **Then** o app mostra o motivo atual de cada um (cobre FR-019, FR-029)
6. **Given** um projeto sem nenhum documento `failed`, **When** a seção é exibida, **Then** a ação de nova tentativa não aparece ou fica desabilitada com a explicação (cobre FR-029)

---

### User Story 7 - Ligar ou desligar a indexação automática dos documentos novos (Priority: P3)

A pessoa decide se os documentos convertidos depois da carga completa entram no índice sozinhos ou só quando ela mandar.

**Why this priority**: É um ajuste de conforto; o índice funciona sem ele, por isso P3.

**Independent Test**: Alternar a opção, recarregar a seção e conferir que o valor mostrado é o devolvido pela API; repetir com a API recusando.

**Acceptance Scenarios**:

1. **Given** a seção "Índice" de um projeto, **When** ela é exibida, **Then** a opção "Indexar automaticamente os documentos novos" mostra o valor atual de `auto_index` (cobre FR-030)
2. **Given** a opção ligada, **When** a pessoa a desliga, **Then** o app grava a escolha pela API e passa a mostrar o valor devolvido por ela (cobre FR-030)
3. **Given** a carga completa ainda não confirmada, **When** a pessoa altera a opção, **Then** a escolha é gravada e a tela explica que ela só passa a valer depois da carga completa (cobre FR-030)
4. **Given** a API recusando a alteração (projeto arquivado ou erro), **When** a pessoa altera a opção, **Then** a tela volta ao valor anterior e mostra a mensagem em português (cobre FR-030, FR-020, FR-031)

---

### User Story 8 - Tudo local, em português e sem tocar na CLI (Priority: P2)

A pessoa que processa documentos sensíveis tem a garantia de que o app, ao cuidar do índice, só conversa com a máquina local (exceto no download explícito dos modelos), de que todas as mensagens estão em português e de que a CLI e a API continuam como antes.

**Why this priority**: É a promessa central do projeto (fonte: `docs/constitution.md`, Princípios I, III e V); é transversal e verificada junto com as demais stories.

**Independent Test**: Observar as conexões do app numa sessão completa (painel, preparar modelos, indexar, tentar de novo), revisar as telas e rodar `convert`, `doctor`, `serve`, `worker` e `embed-worker` pela linha de comando.

**Acceptance Scenarios**:

1. **Given** uma sessão completa de uso, **When** se observam as conexões do processo do app, **Then** todas têm destino `127.0.0.1`; o único acesso à rede é o do processo `--download-models` que a pessoa confirmou (cobre FR-032)
2. **Given** todas as telas e mensagens desta feature, **When** são revisadas, **Then** todo texto visível está em português do Brasil, inclusive as mensagens traduzidas dos códigos de saída e dos estados da API (cobre FR-033)
3. **Given** esta feature entregue, **When** se executam os comandos da CLI e se inspecionam as rotas da API, **Then** o comportamento e os contratos são idênticos aos anteriores (cobre FR-034)
4. **Given** uma sessão completa, **When** se inspecionam telas, mensagens, registros do app e lista de processos, **Then** não há senha nem outra credencial, e o registro do app não contém caminhos de documentos nem a `message` bruta da API (cobre FR-036)
5. **Given** a suíte de testes, **When** `uv run pytest`, `cargo test` e os testes npm rodam, **Then** passam sem Docker, sem broker e sem baixar modelos (cobre FR-037)
6. **Given** as telas novas, **When** se verificam teclado e leitor de tela, **Then** todos os controles, estados e contagens têm rótulo acessível em português e são operáveis só pelo teclado, e as mudanças dinâmicas (estado do worker, progresso, "sem resposta", passos do download, resultado das ações) são anunciadas em português conforme a política de FR-035 (cobre FR-035)

---

### Edge Cases

- **Worker de embeddings parado com indexação pedida**: sem consumidor, as runs ficam sem eventos até o prazo da API e terminam `failed` com `batch_timeout` (mensagem "A indexação demorou mais que o prazo sem receber resultados. Tente indexar de novo."); o app avisa antes de indexar com o worker do app parado, e a falha por prazo é tratada como qualquer outra, com nova tentativa possível (cobre FR-022, FR-029)
- **Worker iniciado por fora do app**: o app não o enxerga nem o encerra; indexar continua possível: com o worker do app parado o app só avisa e pede confirmação (FR-022), sem impedir (cobre FR-007, FR-022)
- **Pasta do repositório movida ou apagada**: a próxima operação do worker ou do download reverifica a pasta, informa em português o que falta e não executa nada (cobre FR-002, FR-011)
- **Modelos apagados do cache por fora do app**: o app não confere o cache (FR-013): o estado segue o registro até o worker recusar iniciar com mensagem em português, quando volta a "pendente"; o app leva a "Preparar modelos de indexação" e exige nova confirmação (cobre FR-013, FR-004, FR-014)
- **Projeto arquivado durante uma indexação**: a API cancela as runs abertas; o app passa a mostrar "projeto arquivado", mantém o status legível e desabilita as ações (cobre FR-020)
- **Dois pedidos concorrentes (duas janelas ou outra origem)**: respostas 409, o 422 da troca de amostra e pedidos idempotentes da API são tratados como estado a exibir, nunca como falha silenciosa (cobre FR-027, FR-031)
- **Projeto com milhares de documentos**: a lista é paginada (padrão 100, no máximo 500 por página) e a seção nunca carrega todos os documentos de uma vez (cobre FR-019)
- **Documentos `absent` e `not_eligible`**: aparecem na contagem e na lista com a explicação, sem serem contados como aptos (cobre FR-016, FR-017, FR-019)
- **Modelo vigente diferente do usado antes**: documentos `outdated` aparecem como desatualizados, com o nome e a revisão do modelo vigente devolvidos pela API; reindexá-los é um pedido como outro qualquer, sem ação especial desta feature (cobre FR-016)
- **API indisponível no meio do acompanhamento**: a atualização periódica mostra "sem resposta" e tenta de novo, sem apagar o último valor conhecido nem apresentá-lo como atual (cobre FR-018, FR-021)
- **Sem espaço em disco durante o download**: a falha é traduzida, a etapa fica "falhou" e a pessoa tenta de novo depois de liberar espaço (cobre FR-011, FR-015)

## Requirements

### Functional Requirements

#### Worker de embeddings no painel de infraestrutura

- **FR-001**: O sistema MUST mostrar, no painel de infraestrutura, o worker de embeddings ao lado do pool de workers de conversão, com estado em português (parado, iniciando, em execução, parado de forma inesperada) e a hora da última verificação. O worker de embeddings MUST NOT rebaixar o indicador resumido da barra lateral para "parcial" quando estiver parado, por ser opcional para a conversão.
- **FR-002**: O sistema MUST oferecer "Iniciar worker de embeddings", que inicia `artigo2md embed-worker` como processo auxiliar do app, pelo ambiente `uv` da pasta do repositório indicada nas configurações, somente com a stack no ar (fila de indexação acessível) e com os modelos de indexação preparados (FR-013). Com a stack parada, pasta do repositório inválida ou modelos não preparados, MUST recusar com mensagem em português que diz o que falta e como resolver, sem iniciar processo e sem baixar nada. Credenciais da fila MUST ir só no ambiente do processo, nunca na tela, em argumento ou em registro (FR-036). Todo valor controlado pelo usuário MUST ser passado como argumento isolado, sem interpretação por shell.
- **FR-003**: O sistema MUST oferecer "Parar worker de embeddings", que solicita o encerramento com calma, aguarda o prazo e, esgotado, força o encerramento; ao final MUST NOT restar processo do worker nem o processo filho de inferência dos modelos.
- **FR-004**: Quando o worker de embeddings terminar de forma inesperada, o sistema MUST mostrá-lo como "parado de forma inesperada" com o motivo traduzido para o português a partir do código de saída (dependências ausentes, credenciais recusadas, topologia incompatível, falha ou modelos indisponíveis), MUST NOT reiniciá-lo automaticamente em laço e MUST oferecer "Reiniciar".
- **FR-005**: O sistema MUST mostrar nos detalhes do worker de embeddings as últimas mensagens dele (em português, já emitidas por ele), nas últimas 200 linhas (descartando as mais antigas) e sem credenciais. O número 200 é parâmetro de desenho herdado do pool de conversão (`MAX_LINES` em `desktop/src-tauri/src/stack/pool.rs`, linha 32; o buffer guarda só linhas de `stderr` já mascaradas e avisos do próprio app, `push_line`, linhas 1016-1021), não requisito do worker de embeddings.
  Critério de teste: a 201ª linha descarta a mais antiga (o buffer fica com 200) e nenhuma linha guardada contém credencial.
- **FR-006**: Ao fechar o app com o worker de embeddings em execução, o sistema MUST pará-lo com o mesmo encerramento com calma de FR-003, em conjunto com o pool de conversão e dentro do teto de fechamento já existente em `desktop-stack-control` (FR-024 e SC-005 dele), sem derrubar a stack.
- **FR-007**: O sistema MUST gerenciar apenas o worker de embeddings que ele mesmo iniciou, MUST NOT iniciar um segundo com um já ativo, MUST NOT encerrar um worker iniciado fora do app e, ao abrir, MUST detectar um worker deixado por sessão anterior do app e oferecer parar ou continuar usando.
- **FR-008**: Quando o ambiente do repositório não tiver as dependências do extra `embeddings` (saída 3 do worker ou do download), o sistema MUST informar em português que faltam as dependências de indexação e mostrar o comando `uv sync --extra embeddings` como texto copiável. O app MUST NOT instalar dependências em nome da pessoa.
- **FR-009**: O aviso de memória livre insuficiente emitido pelo worker MUST ser mostrado ao usuário nos detalhes do worker e MUST NOT ser tratado como falha.

#### Modelos de indexação

- **FR-010**: O sistema MUST acrescentar à lista da primeira execução a etapa "modelos de indexação" (embeddings e reordenação), com estado, tamanho aproximado, onde os arquivos ficam e o aviso de que a internet é necessária só nesta etapa. O tamanho aproximado MUST ser derivado do registro de integridade dos modelos (fonte: `src/artigo2md/embedding/model_registry.py`), nunca digitado à mão.
- **FR-011**: O sistema MUST oferecer "Preparar modelos de indexação", que roda `artigo2md embed-worker --download-models` como processo próprio, nunca por conexão do app. As recusas e falhas do comando (sem internet, disco cheio, interrompido, outra, endereço do hub diferente do padrão, modo offline ligado, dependências ausentes) MUST ser mostradas em português a partir do código de saída e da mensagem fixa do comando, com "Tentar de novo".
- **FR-012**: Como o comando não emite percentual nem eventos estruturados, o sistema MUST mostrar apenas o que o processo informa: qual modelo está sendo baixado, qual já foi conferido, a conclusão e a hora da última mensagem. MUST NOT exibir percentual, velocidade ou tempo restante inventados. A janela MUST continuar respondendo durante o download.
- **FR-013**: O sistema MUST apresentar o estado da etapa de modelos de indexação recalculado a cada abertura do app, sem tratar etapa interrompida como concluída. Como o `embed-worker` não tem verbo de consulta de estado e esta feature não altera a CLI do `document-index` (FR-034), o app MUST guardar um registro do último download concluído com sucesso, gravado só depois de `artigo2md embed-worker --download-models` terminar com código de saída 0 e a linha de conclusão; sem registro, a etapa MUST aparecer como "pendente", e download interrompido ou com falha MUST NOT gravar nem manter registro de conclusão. O app MUST NOT conferir o cache de modelos nem afirmar que os arquivos estão íntegros, e a interface MUST dizer que o estado "preparados" é o do último download concluído pelo app. Quando o worker recusar iniciar por modelos ausentes, adulterados ou fora do registro de integridade (saída 1, FR-004), o app MUST mostrar "modelos indisponíveis", descartar o registro e devolver a etapa a "pendente" (ver Clarifications).
- **FR-014**: Sem a confirmação explícita da pessoa, o sistema MUST NOT baixar os modelos de indexação, nem ao iniciar o app, nem ao iniciar o worker, nem ao pedir uma indexação.
- **FR-015**: Antes de iniciar o download, o sistema MUST comparar o espaço livre no disco da pasta do cache com o tamanho do registro (FR-010) e, se for insuficiente, avisar quanto falta e não iniciar.

#### Status do índice no projeto

- **FR-016**: O sistema MUST mostrar, no detalhe do projeto, uma seção "Índice" com os valores de `GET /index`: aptos (`eligible`), indexados, falhos, pendentes, em andamento, desatualizados, não aptos, ausentes e total, o número de trechos pesquisáveis e o nome e a revisão do modelo vigente. O app MUST exibir os números devolvidos pela API e MUST NOT recalculá-los nem completá-los.
- **FR-017**: A seção MUST ser honesta: sem documento indexado diz "nenhum documento indexado"; zero trechos pesquisáveis é dito explicitamente; documento em andamento nunca é contado como indexado; não aptos e ausentes nunca entram na contagem de aptos; e a frase de progresso tem a forma "X de Y aptos indexados" (nunca porcentagem quando Y é zero).
- **FR-018**: Enquanto houver pedido em curso (`current_request` não nulo) e a seção estiver visível, o sistema MUST atualizar o status por consulta periódica, mostrando o tipo do pedido e `done` de `total`, com a mudança refletida em até 5 segundos (meta de desenho, `[PROPOSTA]`: a API não fixa intervalo de consulta nem emite eventos do índice). Sem pedido em curso, MUST atualizar ao abrir a seção e depois de cada ação. Falha de uma consulta MUST aparecer como "sem resposta" e MUST NOT apagar nem apresentar como atual o último valor conhecido. A seção MUST oferecer o botão "Atualizar", que repete a mesma leitura de status sob demanda (sem criar pedido nem alterar nada): sem pedido em curso não há consulta periódica, e o botão é o caminho de tentar de novo depois de "sem resposta" (decisão da convergência, tarefa 10.12).
- **FR-019**: O sistema MUST listar os documentos do índice com filtro por estado e paginação (padrão 100, máximo 500 por página), mostrando caminho, estado e, quando houver, a mensagem em português da API; para `failed`, também tentativas e quando falhou; para `not_eligible`, o motivo.
- **FR-020**: Em projeto arquivado, o sistema MUST manter o status legível e MUST desabilitar todas as ações de indexação, nova tentativa e alteração de configuração, explicando que o projeto está arquivado.
- **FR-021**: Quando a API responder `database_unavailable`, `index_test_scope` ou estiver fora do ar, o sistema MUST mostrar a mensagem em português correspondente, sem números inventados e sem impedir o uso do resto do projeto.

#### Fluxo de indexação

- **FR-022**: Quando o worker de embeddings que o app gerencia não estiver em execução, o sistema MUST, antes de indexar a amostra, tentar de novo os falhos ou confirmar a carga completa, avisar que não há como confirmar um consumidor da fila de indexação (a API não informa; sem consumidor a run termina `failed` com `batch_timeout`, falha recuperável por nova tentativa) e pedir confirmação explícita ("Indexar mesmo assim"); confirmada, MUST seguir com o pedido; recusada, MUST NOT enviar o pedido. Com o worker do app em execução, MUST NOT exibir esse aviso. O aviso MUST orientar a iniciar o worker pelo painel e MUST NOT impedir quem executa o worker por fora do app (FR-007).
- **FR-023**: Ao acionar "Indexar" num projeto sem amostra concluída e com mais aptos que o tamanho da amostra, o sistema MUST consultar a proposta da API, informar o tamanho da amostra e o total de aptos e só então pedir a amostra com a proposta (corpo ausente); MUST NOT escolher documentos por conta própria.
- **FR-024**: Quando a proposta indicar `is_full_load = true`, o sistema MUST explicar que todos os aptos serão indexados porque o projeto é pequeno e MUST NOT exibir o passo de confirmação da carga completa.
- **FR-025**: O sistema MUST mostrar o resultado da amostra (documentos, indexados, falhos, taxa de falha, tempo, bytes e trechos medidos) e a estimativa da carga completa com o rótulo devolvido pela API, apresentada como estimativa derivada do medido, nunca como garantia. Amostra em curso (`finished = false`) MUST ser mostrada como em andamento, sem resultado final.
- **FR-026**: A carga completa MUST exigir amostra concluída e confirmação explícita da pessoa em diálogo que mostre o resumo da amostra e a estimativa. O pedido MUST enviar a confirmação literal e o `request_id` da amostra corrente (obtido do resultado da amostra); sem confirmação, nenhum documento fora da amostra MUST ser indexado. Pedido repetido MUST ser tratado como o mesmo pedido, sem duplicar.
- **FR-027**: A seção MUST oferecer uma única ação principal que reflete a fase do índice (indexar amostra, indexar o restante, tentar de novo os que falharam), desabilitando as que a API recusaria (sem aptos, projeto arquivado, amostra em curso, carga completa em curso) com a explicação em português. Quando a API recusar mesmo assim por estado (409: `invalid_transition`, `index_sample_required`, `project_archived`), o app MUST mostrar o motivo e recarregar o status. A troca de amostra na confirmação da carga completa (`sample_request_id` diferente da amostra corrente) NÃO é 409: a API responde 422 `validation_failed` (`http-index.md`, linhas 298 e 312-313; `api/routes/index.py`, linhas 330-331) e o app a trata como em US5-6 (recarrega a amostra e pede nova confirmação), mostrando a `message` da API sem inventar texto.
- **FR-028**: Com taxa de falha da amostra acima de zero, o sistema MUST mostrar a taxa e os documentos falhos antes do botão de confirmar a carga completa, sem bloquear a decisão da pessoa.
- **FR-029**: O sistema MUST oferecer "Tentar de novo os que falharam": para todos os falhos (pedido sem lista de documentos) ou para os selecionados (no máximo 100 por pedido, recusando seleção maior com orientação). Pedido repetido MUST ser tratado como o mesmo pedido; a falha de um documento MUST NOT impedir os demais.
- **FR-030**: O sistema MUST oferecer a opção "Indexar automaticamente os documentos novos", mostrando o valor atual de `auto_index`, gravando a escolha pela API e passando a mostrar o valor devolvido por ela; antes da carga completa confirmada, MUST explicar que a escolha só passa a valer depois dela. Em caso de erro, MUST voltar ao valor anterior e mostrar a mensagem.
- **FR-031**: Toda resposta de erro da API MUST ser mostrada pela `message` em português do envelope de erro, nunca pelo texto bruto de rede ou de driver, e `index_queue_unavailable` MUST orientar a iniciar a infraestrutura. Respostas 404 de projeto inexistente MUST levar a "o projeto não existe mais".

#### Transversais

- **FR-032**: O app MUST conectar-se somente a `127.0.0.1` nesta feature, e o único acesso à rede MUST ser o do processo `--download-models` confirmado pela pessoa (FR-014). MUST NOT haver telemetria nem verificação de atualização.
- **FR-033**: Todo texto visível ao usuário desta feature MUST estar em português do Brasil.
- **FR-034**: Esta feature MUST NOT alterar rota, mensagem de erro, contrato de fila nem o comportamento de `convert`, `serve`, `doctor`, `worker` e `embed-worker`.
- **FR-035**: Os controles e estados novos MUST ter rótulo acessível em português, ser operáveis só pelo teclado e não depender só de cor para indicar estado. As mudanças dinâmicas desta feature MUST ser anunciadas ao leitor de tela, e não só rotuladas: (a) mudança de estado do worker de embeddings; (b) andamento (`done` de `total`, atualizado por consulta periódica) e conclusão do pedido de indexação; (c) "sem resposta" da API e a retomada; (d) passos do download dos modelos (modelo em download, modelo conferido, concluído, falhou); (e) resultado de cada ação (sucesso ou erro). `[PROPOSTA]` de política (parâmetro de desenho a validar na verificação manual): região ao vivo educada (`aria-live="polite"`, `role="status"`) para estado e progresso; região de alerta (`role="alert"`) para erros; progresso anunciado só em mudança de estado do pedido, em marcos (25%, 50%, 75% de `done` sobre `total`) e na conclusão, nunca a cada consulta de 2 s, com intervalo mínimo de 10 s entre anúncios de progresso; texto sempre em português.
- **FR-036**: O sistema MUST NOT exibir, registrar ou passar em argumento senha ou outra credencial, e o registro do app MUST conter só códigos, estados e contagens, sem caminhos de documentos nem a `message` bruta da API.
- **FR-037**: Os testes desta feature MUST rodar sem Docker, sem broker e sem baixar modelos, usando respostas simuladas dos contratos; testes que exigem Docker ou modelos reais MUST ser opt-in.

### Key Entities

- **Worker de embeddings**: o processo auxiliar nativo iniciado pelo app, com estado (parado, iniciando, em execução, parado de forma inesperada), últimas 200 mensagens e o motivo da última parada.
- **Etapa de modelos de indexação**: etapa da primeira execução (embeddings e reordenação) com estado, tamanho aproximado, confirmação do usuário e a última mensagem do download.
- **Status do índice do projeto**: as contagens por estado, os trechos pesquisáveis, o modelo vigente, a indicação de carga completa confirmada, a opção de indexação automática e o pedido em curso, todos como devolvidos pela API.
- **Pedido de indexação**: amostra, carga completa ou nova tentativa, com `done` de `total`.
- **Amostra**: o conjunto proposto pela API e o resultado medido, com a estimativa rotulada da carga completa.
- **Documento do índice**: caminho, estado, motivo ou mensagem em português, tentativas e instante da falha.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Em 100% das conferências, cada número da seção "Índice" é igual ao da resposta correspondente da API, e nenhum documento em andamento, não apto ou ausente é contado como indexado.
- **SC-002**: Com os modelos preparados e a infraestrutura no ar, a pessoa vai de "worker de embeddings parado" a "amostra em andamento" em no máximo 3 ações, sem digitar comando.
- **SC-003** `[PROPOSTA]` (FR-018): Durante um pedido em curso, a tela reflete a mudança de progresso em até 5 segundos em 100% das observações. **Medido (tarefa 9.4.1)**: com relógio falso (`desktop/tests/index-measure.test.ts`), a mudança feita pela API logo depois de uma consulta aparece na tela em 2000 ms (o pior caso é um ciclo de consulta, `INDEX_POLL_MS = 2000`), dentro dos 5 s; o valor de 2 s proposto foi confirmado. "Sem resposta" aparece em até uma consulta mais o prazo de leitura (2 s + 5 s = 7000 ms medidos), valor que o SC-003 não cobre (ele trata do progresso).
- **SC-004**: Zero conexões do app para destinos diferentes de `127.0.0.1` numa sessão completa, exceto as do processo de download que a pessoa confirmou.
- **SC-005** `[PROPOSTA — a validar na medição]`: Após "Parar worker de embeddings", em até 60 segundos (o `embed-worker` não tem opção de prazo de encerramento; o 60 s acompanha o teto de fechamento de `desktop-stack-control`) não resta nenhum processo do worker nem de inferência em 100% das tentativas. **Medido (tarefa 9.4.2)**: o orçamento padrão do gerente é `term_wait` 30 s + `kill_wait` 5 s = 35 s, dentro dos 60 s (`stack::embed_worker::tests::the_default_stop_budget_fits_inside_sixty_seconds`); com fakes, nenhum processo do grupo resta nem durante o carregamento dos modelos com um filho vivo (`stopping_while_the_models_load_with_a_live_child_leaves_no_process_in_time`) nem em lote em inferência (`stopping_a_batch_in_inference_leaves_no_process_in_time`), ambos com a parada medida abaixo de 60 s. Prazos reduzidos (800 ms) nos fakes; a medição com o worker real e modelos reais fica no cenário 3 do quickstart (opt-in manual, pendente).
- **SC-006**: Zero documentos fora da amostra são indexados antes da confirmação explícita da carga completa em 100% dos testes.
- **SC-007**: Zero ocorrências de senha ou outra credencial em tela, mensagens, registros do app e lista de processos durante uma sessão completa.
- **SC-008**: 100% do texto visível desta feature está em português, verificado por revisão de todas as telas e mensagens.
- **SC-009**: Nenhum percentual, velocidade ou tempo de download é exibido sem fonte: durante o download dos modelos, 100% dos valores de progresso mostrados correspondem a mensagens reais do processo.
- **SC-010**: As suítes `uv run pytest`, `cargo test` e `npm test` passam em 100% sem Docker, sem broker e sem baixar modelos.
- **SC-011**: Em verificação manual com VoiceOver, 100% dos controles e estados novos são anunciados em português e operáveis só pelo teclado, e o anúncio das mudanças dinâmicas (FR-035) é ouvido em português, sem repetição a cada consulta.

## Delta Requirements

**Skip**: o corpus canônico `docs/specs/current/` não existe neste projeto, e as mudanças em features anteriores (linha no painel de `desktop-stack-control`, etapa na lista da primeira execução, seção no detalhe do projeto de `desktop-projects`) são aditivas e registradas no cabeçalho desta spec — feature-00c, 2026-12-10
