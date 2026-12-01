# Tarefas artigo2md desktop - Gestão de projetos no app desktop (desktop-projects)

Escopo: backlog da feature `desktop-projects` (área "Projetos" do app desktop em `desktop/`): requisitos a fechar a partir dos checklists, fundação do núcleo Rust, cliente HTTP loopback da `project-api`, seleção/listagem/cópia de PDFs, árvore com status, interface Svelte, ação mínima "Processar" e qualidade. Fontes: `docs/specs/desktop-projects/spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `contracts/project-api-usage.md`, `contracts/commands.md` e `checklists/{ux,api,security}.md`.

**Legenda de status:**
- `[ ]` Pendente
- `[~]` Em andamento
- `[x]` Concluido
- `[!]` Bloqueado

**Legenda de criticidade:**
- `[C]` Critico - Impacto de seguranca, privacidade (100% local) ou integridade de arquivos do usuario
- `[A]` Alto - Funcionalidade essencial
- `[M]` Medio - Necessario mas sem urgencia imediata

**Convencoes deste backlog:**
- Comandos de teste e build existentes (lidos de `desktop/package.json` e `desktop/src-tauri/Cargo.toml`; `desktop/README.md` descreve a ordem): `cd desktop/src-tauri && cargo test` (roda antes: grava `src-tauri/target/contract-samples.json`), `cd desktop && npm test` (`vitest run`), `cd desktop && npm run build` (`vite build`). Não existe script de lint em `package.json` nem seção de lint em `Cargo.toml`: nenhuma tarefa inventa um. Gate do operador (`.gate_command`): `uv run pytest` na raiz.
- Rotas, campos, códigos e limites da `project-api` só com fonte (`docs/specs/project-api/contracts/http-api.md`, `src/artigo2md/api/`). Interfaces novas desta feature ficam rotuladas `[PROPOSTA — a validar na implementação]`.
- Mensagens ao usuário em português do Brasil; toda sintaxe (arquivos, funções, comandos Tauri, rotas, chaves de JSON) em inglês.
- Tier de entrega: não informado na invocação (`/feature-00c` não o propaga); backlog completo.
- Gate de dependências: a stack (Rust + Tauri + Svelte) já está decidida e ratificada no `desktop-shell`; não há decisão estrutural de stack pendente. A única dependência nova (`reqwest`) tem a verificação de licença na tarefa 2.1, antes de qualquer código que a use.

**Dependências de decisão humana (isolamento dos 7 itens `{humano}` abertos):**

Nenhum destes itens foi respondido pelo operador; nenhuma tarefa os marca nem inventa resposta. Tudo o que depende deles está na FASE 10, cada tarefa com a dependência declarada no título. As demais fases (1 a 9) NÃO esperam por eles: cada tarefa delas implementa só o comportamento já definido na spec/plan.

| Item | Pergunta aberta | Tarefa condicionada | O que as demais fases fazem enquanto isso |
|------|-----------------|---------------------|-------------------------------------------|
| ux CHK013 | Cancelar cópia/listagem em andamento entra no escopo? | 10.1 | 4.3, 4.4 e 7.2 entregam progresso sem botão de cancelar |
| ux CHK018 | Pastas expandidas e "Mostrar arquivados" persistem? | 10.2 | 6.2, 7.1 e 8.1 guardam esse estado só em memória na sessão; `settings.json` v2 (2.4) não ganha campos de interface |
| ux CHK022 | Nível de acessibilidade (leitor de tela, contraste)? | 10.3 | 1.3.3 e 8.1.5 cobrem só teclado e foco mínimos (ux CHK021) |
| ux CHK027 | Profundidade do acabamento visual e densidade da árvore? | 10.4 | 8.1 entrega a árvore funcional dentro de SC-003, sem animações |
| api CHK021 | A orientação "conferir Configurações" basta quando a pasta de dados diverge da stack? | 10.5 | 7.2.5 mostra a orientação já prevista na spec (edge case "Pasta de dados configurada diferente") |
| security CHK007 | O dono do produto aceita o risco residual do plan? | 10.6 | 5.1 e 4.4 implementam os controles do plan; o aceite formal só é registrado em 10.6 |
| security CHK020 | O que entra no log local e por quanto tempo? | 10.7 | 2.3.6 define só um comportamento interino conservador (log sem caminhos de PDFs nem `message` da API) |

---

## FASE 1 - Requisitos: alinhar documentos às fontes e fechar gaps dos checklists

Somente edição de documentos em `docs/specs/desktop-projects/`; nenhum código. Origem: os 3 conflitos/ambiguidades e os gaps `[Gap]` abertos dos checklists.

### 1.1 Alinhar spec, plan e contratos à project-api real (conflitos) `[A]`

Ref: `checklists/api.md` CHK002 e CHK003; `checklists/security.md` CHK014; fontes: `docs/specs/project-api/contracts/http-api.md` (linha 83 `GET /v1/projects/{project_id}`; linhas 134-135 jobs), `src/artigo2md/api/routes/projects.py` (`@router.get("/{project_id}")`), `src/artigo2md/api/routes/jobs.py` (`enqueue_document`, `enqueue_project`), `docs/specs/desktop-shell/spec.md` FR-030.

- [x] 1.1.1 (api CHK002) Confirmar na fonte que `GET /v1/projects/{project_id}` existe e devolve 200 `Project` ou 404, e incluir a operação "Conferir que o projeto existe e está ativo" na tabela "Contratos da project-api que esta feature consome" da spec, citando `http-api.md` linha 83 e `routes/projects.py`
- [x] 1.1.2 (api CHK002) Conferir que `contracts/project-api-usage.md` e o passo 1 de `add_selection` em `contracts/commands.md` descrevem a mesma rota e a mesma resposta; corrigir a divergência se houver
- [x] 1.1.3 (api CHK003) Reescrever SC-010 separando o pedido do projeto (`{"engine": "auto", "not_processed": true}`) do pedido do documento (sem corpo; o padrão da API é `"auto"`, `http-api.md` linha 134), de modo coerente com FR-030(b) e com a tabela de contratos
- [x] 1.1.4 (security CHK014) Comparar FR-010 e o edge case "Atalhos simbólicos" da spec com FR-030 do `desktop-shell` e a Decision 5 do `research.md`; alinhar a spec ao que a fonte decide (atalho que aponta para fora da pasta escolhida nunca é seguido; ciclo não repete)
- [x] 1.1.5 <!-- bloqueio humano registrado: block-003 / dec-029; comportamento só entra na spec após a resposta --> (security CHK014) Para os dois casos que a fonte NÃO decide (PDF que é atalho para outro dentro da pasta; arquivo avulso de "Adicionar arquivo…" que é atalho) NÃO escolher: registrar bloqueio humano (`bloqueios.sh register`) com as opções e a recomendação do agente; o comportamento só entra na spec depois da resposta — RESPONDIDO (block-003, dec-030): opção 2, aplicada em FR-046, spec (Edge Cases), research Decision 5, plan, data-model, commands.md e security CHK014
- [x] 1.1.6 Verificação: `grep` na spec confirma `GET /v1/projects/{project_id}` na tabela e SC-010 sem a frase ambígua; registrar o resultado na Decisão da etapa

### 1.2 Requisitos de estados e feedback da interface `[A]`

Ref: `checklists/ux.md` CHK002, CHK003, CHK009, CHK014; `research.md` Decision 8.

- [x] 1.2.1 (ux CHK002) Escrever na spec o requisito do estado de um projeto aberto sem fontes ou documentos (texto em português; ações "Adicionar pasta…" e "Adicionar arquivo…" em projeto ativo; nenhuma ação em projeto arquivado), com cenário de aceitação
- [x] 1.2.2 (ux CHK003) Escrever o requisito do indicador de carregamento da lista de projetos, da árvore e da abertura do Markdown (texto em português, sem bloquear a janela), ligado a FR-017
- [x] 1.2.3 (ux CHK009) Quantificar "janela responsiva" em FR-017, FR-026 e SC-002 com um limite objetivo marcado `[PROPOSTA — a validar na implementação]`; o valor é política de interface a medir em teste, nunca uma medição afirmada sem execução
- [x] 1.2.4 (ux CHK014) Subir da Decision 8 do `research.md` para a spec a regra "uma operação de adicionar por vez" (erro `operationInProgress`; ações de adicionar e "Atualizar pasta" desabilitadas durante a operação, valendo para diálogo e para soltar)
- [x] 1.2.5 Marcar `[x]` com citação, em `checklists/ux.md`, apenas CHK002, CHK003, CHK009 e CHK014, depois de a spec estar ajustada; NÃO tocar nos itens `{humano}`
- [x] 1.2.6 Verificação: `grep` dos novos requisitos na spec e conferência de que cada um tem FR identificável para o mapa FR → tarefa

### 1.3 Requisitos de fluxo, tema e teclado `[A]`

Ref: `checklists/ux.md` CHK016, CHK021, CHK023; `contracts/commands.md` (`refresh_source`); `docs/specs/desktop-shell/spec.md` FR-021.

- [x] 1.3.1 (ux CHK016) Alinhar FR-011 e US2-6 ao contrato existente: `refresh_source` só aceita fonte `folder` + `in_place` (`contracts/commands.md`) e o app não guarda o caminho do original de uma cópia; "Atualizar pasta" não é oferecido para fonte copiada, com texto explicativo em português
- [x] 1.3.2 (ux CHK023) Declarar em requisito que as telas novas herdam o tema (claro, escuro, sistema) e o tamanho de texto do `desktop-shell`, citando FR-021 dele
- [x] 1.3.3 (ux CHK021) Escrever o requisito mínimo de teclado e foco para a árvore, `ModeDialog`, `ConfirmDialog` e as ações "Processar" (ordem de foco, ativação por teclado, fechar diálogo, foco devolvido), marcado `[PROPOSTA]`; leitor de tela e contraste NÃO entram aqui: dependem de ux CHK022 (tarefa 10.3)
- [x] 1.3.4 Marcar `[x]` com citação, em `checklists/ux.md`, apenas CHK016, CHK021 e CHK023, depois da spec ajustada; NÃO marcar CHK022
- [x] 1.3.5 Verificação: `grep` dos três requisitos na spec

### 1.4 Requisitos de API e de erros `[A]`

Ref: `checklists/api.md` CHK008, CHK011, CHK012; `http-api.md` linha 154 (Markdown), "Representações"; `contracts/project-api-usage.md` ("Códigos de erro e como a interface os apresenta").

- [x] 1.4.1 (api CHK008) Acrescentar a FR-028 e à US4 o tratamento de 403 `path_not_allowed` ("Arquivo não encontrado", como já está em `project-api-usage.md`) e de 503 `data_dir_unavailable` (mensagem da API mais orientação), citando `http-api.md` linha 154
- [x] 1.4.2 (api CHK011) Definir o que mostrar quando `skipped` ou `failed` têm muitos itens: escolher um limite numérico como política de interface, marcado `[PROPOSTA]`; não atribuir o número à API
- [x] 1.4.3 (api CHK012) Definir o tratamento de `kind` e `mode` desconhecidos: conferir os valores existentes em `http-api.md`; valor desconhecido mostra rótulo genérico em português sem quebrar a árvore, análogo a FR-023
- [x] 1.4.4 Marcar `[x]` com citação, em `checklists/api.md`, apenas CHK002, CHK003, CHK008, CHK011 e CHK012; NÃO marcar CHK021
- [x] 1.4.5 Verificação: `grep` dos três requisitos na spec e coerência com `data-model.md` (valores enumerados)

### 1.5 Requisitos de disco e segurança local `[C]`

Ref: `checklists/security.md` CHK012, CHK013, CHK015; `research.md` Decisions 5 e 6; `http-api.md` linha 18 (JSON UTF-8).

- [x] 1.5.1 (security CHK012) Escrever o requisito sobre arquivo parcial deixado por encerramento do app no meio da cópia: o parcial (`.<nome>.artigo2md-partial`) nunca é registrado nem listado, e a limpeza dos parciais antigos acontece ao iniciar nova cópia na mesma raiz; marcado `[PROPOSTA]`
- [x] 1.5.2 (security CHK013) Escrever o requisito da pasta de dados escolhida além de "existe": ser diretório e gravável; avaliar e propor se deve recusar raiz do volume ou pasta pessoal; manter a regra de FR-021 de não validar que coincide com a da stack; atualizar FR-021 e US5-10 de forma consistente; marcado `[PROPOSTA]`
- [x] 1.5.3 (security CHK015) Escrever o requisito de nomes de arquivo que não são UTF-8: ignorados e informados ao usuário com a contagem (a API só aceita JSON UTF-8, `http-api.md` linha 18)
- [x] 1.5.4 <!-- CHK012, CHK013 e CHK015 marcados; CHK014 permanece aberto (1.1.5, block-003) --> Marcar `[x]` com citação, em `checklists/security.md`, apenas CHK012, CHK013, CHK014 (se 1.1.4 e 1.1.5 estiverem resolvidos) e CHK015; NÃO marcar CHK007 nem CHK020
- [x] 1.5.5 Verificação: `grep` dos requisitos na spec e coerência com `research.md` Decisions 5 e 6

### 1.6 Verificação cruzada dos documentos ajustados `[M]`

Ref: `plan.md` ("Mapa FR → componente"); `data-model.md`; `contracts/commands.md`.

- [x] 1.6.1 Atualizar o "Mapa FR → componente" do `plan.md` e, se um requisito novo exigir, `contracts/commands.md` e `data-model.md` (códigos de `ErrorCode`, campos de `AddOutcome`), mantendo o rótulo `[PROPOSTA]`
- [x] 1.6.2 Rodar a skill `analyze` (somente leitura) sobre spec, plan e contratos e tratar achados de severidade alta
- [x] 1.6.3 Verificação: nenhum conflito de rota, corpo ou limite entre spec, plan, `project-api-usage.md` e `commands.md`

---

## FASE 2 - Fundação do núcleo Rust

Ref: `plan.md` ("Technical Context", "Limites", "Project Structure"); `research.md` Decisions 2, 4, 10 e 11; `data-model.md` seções 1 a 3.

### 2.1 Dependência `reqwest` e verificação de licenças `[C]`

Ref: FR-032; Princípio II da constitution 1.2.0 (`docs/constitution.md`); `research.md` Decision 2; pendência (a) do plan; `desktop/README.md` ("Licenças das dependências").

- [x] 2.1.1 Em `desktop/src-tauri/Cargo.toml`, adicionar `reqwest` com versão `=0.13.5`, `default-features = false` e `features = ["json"]` (plan, "Technical Context")
- [x] 2.1.2 Regenerar `Cargo.lock` e rodar, em `desktop/src-tauri`, `cargo tree --target aarch64-apple-darwin` e `cargo metadata --format-version 1 --filter-platform aarch64-apple-darwin --locked` para listar o grafo real no alvo macOS arm64
- [x] 2.1.3 Listar a licença (campo `license` do `cargo metadata`) de cada crate que o `reqwest` acrescentou ao grafo e comparar com o Princípio II
- [x] 2.1.4 <!-- nenhuma licença fora do Princípio II: nada a bloquear --> Se QUALQUER licença estiver fora do Princípio II: registrar bloqueio humano, NÃO prosseguir com 2.2 a 2.4 que dependam do cliente e NÃO escolher substituto sem aprovação
- [x] 2.1.5 Registrar o resultado (crates novos e licenças, com o comando usado) na seção de licenças do `plan.md` e em `desktop/README.md`
- [x] 2.1.6 Teste: `cd desktop/src-tauri && cargo test` continua verde com a dependência (nenhum código novo ainda)

### 2.2 Validar `tauri::ipc::Channel` com a capability vazia `[A]`

Ref: `research.md` Decision 4 ("A validar na implementação"); `contracts/commands.md` (cabeçalho); pendência (b) do plan; `desktop/src-tauri/capabilities/default.json`.

- [x] 2.2.1 Confirmar o estado atual de `desktop/src-tauri/capabilities/default.json` (`"permissions": []`) e de `tauri.conf.json` (CSP) antes do spike — EVIDÊNCIA: capabilities/default.json lido: `"permissions": []`, `"windows": ["main"]`; CSP com `connect-src ipc: http://ipc.localhost` (tauri.conf.json)
- [x] 2.2.2 `cd desktop && npm ci` e conferir que `Channel` é exportado por `@tauri-apps/api/core` 2.12.5 (Decision 4, item b) — EVIDÊNCIA: `npm ci` ok; `node_modules/@tauri-apps/api/core.d.ts:103: declare class Channel<T = unknown>`, versão 2.12.5
- [x] 2.2.3 Spike mínimo e descartável: um comando Rust que recebe um `Channel` e envia uma mensagem, chamado pela interface com a capability vazia; executar com `npm run tauri dev` (README); se o ambiente não permitir janela gráfica, registrar bloqueio humano pedindo a verificação manual, sem declarar o resultado — EVIDÊNCIA: sem janela gráfica (não usada, por instrução do operador): spike feito por código-fonte do tauri 2.12.7 e teste `tauri::test` com `generate_context!()` real: `test result: ok. 3 passed; 0 failed` (small, large via fetch, controle negativo da ACL)
- [x] 2.2.4 Resultado positivo: registrar a validação (com data e versão) na Decision 4 do `research.md` e remover o "a validar" de `contracts/commands.md`. Resultado negativo: adotar o plano B (consulta periódica, `poll_drag_drop` e `get_operation_progress`), registrar Decisão e atualizar `commands.md`, `data-model.md` e as tarefas 4.1, 4.4 e 7.2 — EVIDÊNCIA: resultado positivo registrado na Decision 4 do research.md (2026-11-26) e o 'a validar' removido de commands.md e plan.md; plano B mantido só como contingência
- [x] 2.2.5 Remover todo o código do spike (nada dele permanece no repositório) — EVIDÊNCIA: `tests/spike_channel.rs` removido e a feature `test` do dev-dependency revertida (`git status` sem `desktop/src-tauri/tests`)
- [x] 2.2.6 Teste: `cd desktop && npm test` (`tests/security-config.test.ts`) continua verde com a capability e a CSP inalteradas — EVIDÊNCIA: `tests/security-config.test.ts` já existia e foi estendido (capability `[]`, connect-src inalterado: prod `ipc: http://ipc.localhost`, dev + Vite); `npx vitest run tests/security-config.test.ts` verde; `git diff --stat` de `tauri.conf.json` e `capabilities` vazio

### 2.3 Limites, códigos de erro e modelos de dados `[A]`

Ref: `plan.md` ("Limites", "Convenções de Borda"); `data-model.md` seções 1 e 2; `research.md` Decision 11; FR-006.

- [x] 2.3.1 Criar as constantes novas em `desktop/src-tauri/src/limits.rs` (`API_CONNECT_TIMEOUT_MS`, `API_REQUEST_TIMEOUT_MS`, `MAX_API_JSON_BYTES`, `MAX_PATHS_PER_BATCH`, `MAX_BATCH_BODY_BYTES`, `MAX_PENDING_SELECTIONS`, `DEFAULT_API_PORT`) com os valores e fontes do plan; reaproveitar `MAX_MARKDOWN_BYTES` — EVIDÊNCIA: `limits.rs` com as 7 constantes novas (valores e fontes do plan); `MAX_MARKDOWN_BYTES` reaproveitado
- [x] 2.3.2 Estender `error.rs` com `apiUnavailable`, `apiError` (com `api: { status, code, message }`), `dataDirMissing`, `dataDirUnavailable`, `operationInProgress`, `selectionExpired`, `invalidPort`, `invalidName`, `projectArchived`, `invalidDataDir` e os códigos de `commands.md`; `detail` continua `null` — EVIDÊNCIA: `error.rs`: 10 códigos novos + `AppError::api_error` (campo `api`, `detail` de log só `status=… code=…`); testes `api_error_carries_body_but_log_detail_has_no_message` e `non_api_errors_have_no_api_field_and_new_codes_are_camel_case`
- [x] 2.3.3 Criar `api_types.rs` com os DTOs da project-api (`Project`, `Source`, `DocumentOutcomes`, `DocumentStatus`, `ResultSummary`, `Job`, corpo de erro) em `snake_case`, sem `deny_unknown_fields`, campos exatamente os de `data-model.md` seção 1 (fonte `http-api.md`, "Representações") — EVIDÊNCIA: `api_types.rs` (snake_case, sem `deny_unknown_fields`; `ResultSummary` só presença, conforme data-model)
- [x] 2.3.4 Criar `project_model.rs` com os modelos IPC `camelCase` da seção 2 de `data-model.md` (`ProjectSummary`, `ProjectTree`, `SourceNode`, `TreeNode`, `SelectionInfo`, `AddOutcome`, `OperationProgress`, `EnqueueProjectOutcome`, `EnqueueDocumentOutcome`, `ProjectMarkdown`, `ApiStatus`, `DragDropSignal`) e as conversões a partir dos DTOs — EVIDÊNCIA: `project_model.rs` com os 12 modelos IPC camelCase e as conversões `From<Project>`, `From<EnqueueBatch>`
- [x] 2.3.5 Teste Rust: desserialização de amostras copiadas de `http-api.md`, campo desconhecido aceito, serialização IPC em `camelCase`, `AppError.detail` sempre `null` — EVIDÊNCIA: testes em `api_types.rs` (3) e `project_model.rs` (4) com amostras montadas das tabelas de `http-api.md` (não são respostas reais capturadas); `cargo test`: `test result: ok. 84 passed; 0 failed`
- [x] 2.3.6 Comportamento interino conservador de log (até a resposta de security CHK020, tarefa 10.7): usar o `log.rs` existente registrando só código e categoria do erro, sem caminhos de PDFs do usuário e sem o `message` da API — EVIDÊNCIA: cumprido por construção: `AppError::api_error` loga só `status` e `code` (teste `…log_detail_has_no_message`), e os demais erros não levam caminho para a interface; a política definitiva fica para a 10.7
- [x] 2.3.7 Registrar as amostras novas no `contract-samples.json` gerado pelo `cargo test` (alimenta `tests/contract.test.ts`) — EVIDÊNCIA: `commands.rs` grava `projectModels` e `projectErrors` em `target/contract-samples.json` (chaves próprias; `errors` do desktop-shell intocado)

### 2.4 Configurações v2: porta da API e pasta de dados `[A]`

Ref: FR-021, SC-011; `research.md` Decision 10; `contracts/commands.md` ("Configurações"); `data-model.md` seção 3.

- [x] 2.4.1 `model.rs`: `AppSettings`/`UserSettings` com `schemaVersion: 2`, `apiPort` (1 a 65535, padrão 8778) e `dataDir` (texto ou `null`), `deny_unknown_fields`; novo `DataDirInfo` com `available` calculado na leitura — EVIDÊNCIA: `model.rs` com SCHEMA_VERSION 2, `AppSettings`/`UserSettings` com `apiPort` (u16, padrão 8778) e `dataDir` só no `AppSettings` (`required_nullable`), `deny_unknown_fields`, `AppSettingsV1` para migração, `DataDirInfo`/`PickDataDirResponse`/`ResetSettingsResponse`; `StartupState.dataDir`; `cargo test` 107 passed
- [x] 2.4.2 `settings.rs`: migrar `schemaVersion: 1` válido sem o aviso `settingsReset`; `dataDir` só escrito pelo Rust; "Restaurar padrões" limpa `dataDir`, volta a porta a 8778 e preserva `lastFolder` — EVIDÊNCIA: `settings.rs` `migrate_v1` (v1 válido migra em memória sem `settingsReset`, regravado em v2 na próxima gravação), `set_data_dir` (só o Rust), `reset` limpa `dataDir`/porta e preserva `lastFolder`; testes `valid_v1_file_migrates_without_the_reset_warning`, `reset_clears_data_dir_and_restores_the_default_port`
- [x] 2.4.3 `commands.rs`: estender `get_startup_state`, `save_settings` (`invalidSettings`, `invalidPort`) e `reset_settings`; criar `pick_data_dir` (`blocking_pick_folder`, `paths::canonical_root`; cancelar devolve `dataDir: null` sem mudar nada); registrar em `lib.rs` — EVIDÊNCIA: `commands.rs` `startup_state` com `dataDir`, `reset_settings` devolve `{settings, dataDir: null}`, `pick_data_dir` (`blocking_pick_folder`, cancelar = `dataDir: null`), registrado em `lib.rs`; `invalidPort` em `settings.rs::check_port`; sincronia mínima do front (`types.ts`, `api.ts`, `settings.svelte.ts`, `messages.ts` com textos provisórios de `invalidPort`/`invalidDataDir`) para manter `npm test` verde — o restante fica na 6.1/6.3
- [x] 2.4.4 Aplicar a validação da pasta de dados decidida em 1.5.2 e escrita em FR-021 (diretório, gravável, recusa da raiz do volume e da pasta pessoal `[PROPOSTA]`); recusar com `invalidDataDir` e mensagem em português quando inválida — EVIDÊNCIA: novo `data_dir.rs` `validate_data_dir` (inexistente → `folderUnavailable`; não diretório, raiz do volume, pasta pessoal e pasta sem gravação → `invalidDataDir`; sem leitura → `permissionDenied`); prova de gravação por arquivo-sonda criado e removido na própria pasta; a `[PROPOSTA]` de FR-021 (raiz e pasta pessoal) foi implementada como escrita, `HOME` via variável de ambiente; teste `refused_data_dir_keeps_the_previous_one`
- [x] 2.4.5 Teste Rust: v2 válido, migração de v1, porta fora da faixa, `dataDir` nunca aceito vindo da interface, reset, pasta que deixou de existir (`available: false`) — EVIDÊNCIA: testes em `settings.rs`, `model.rs`, `data_dir.rs` e `commands.rs` (v2 válido, migração de v1, `port_outside_the_range_is_invalid_port_and_nothing_is_written`, `data_dir_is_never_accepted_from_the_interface`, reset, `startup_exposes_data_dir_info_with_availability` com `available: false`); `cargo test` `107 passed; 0 failed`; `npm test` `138 passed`; `contract-samples.json` ganhou `pickDataDir`, `getStartupStateWithDataDir`, `getStartupStateDataDirGone`, `errors.invalidPort`/`invalidDataDir`
- [x] 2.4.6 Teste Rust: nenhum arquivo de `desktop/src-tauri/src` referencia `stack/.env` (SC-011), com o próprio teste excluído da varredura — EVIDÊNCIA: `data_dir.rs::no_source_file_references_the_stack_env_file` varre `src/**/*.rs` (agulha montada em tempo de execução, então o próprio teste não aparece; a citação de `stack/.env.example` em comentário de `limits.rs` é descontada); passa

---

## FASE 3 - Cliente HTTP loopback e comandos de projetos, Markdown e Processar

Ref: `contracts/project-api-usage.md`; `contracts/commands.md`; FR-001, FR-003 a FR-009, FR-020, FR-027, FR-028, FR-030, FR-034, FR-035.

### 3.1 Cliente `api_client.rs` restrito a 127.0.0.1 `[C]`

Ref: FR-001, FR-006; `plan.md` ("Superfície de segurança", linha SSRF); `research.md` Decision 1; `contracts/project-api-usage.md` ("Conexão").

- [x] 3.1.1 `ApiClient::new(port: u16)` monta `http://127.0.0.1:{port}`; o tipo não aceita host nem URL; `no_proxy()`, `redirect::Policy::none()` e timeouts `API_CONNECT_TIMEOUT_MS` e `API_REQUEST_TIMEOUT_MS` — EVIDÊNCIA: `api_client.rs` `ApiClient::new(port: u16)` monta `http://127.0.0.1:{port}` (único argumento é a porta), `no_proxy()`, `redirect::Policy::none()`, timeouts de `limits.rs`; teste `base_is_always_loopback_with_the_given_port_only`
- [x] 3.1.2 Funções de rota que montam os caminhos exatos de `project-api-usage.md` só a partir de ids inteiros e da única querystring `include_archived` — EVIDÊNCIA: módulo `route` com as 12 funções de caminho (só `u64` e `bool` de `include_archived`); id 0 → `notFound` sem chamar a API (`check_id`); teste `routes_are_the_exact_paths_of_the_usage_contract`
- [x] 3.1.3 Leitura de resposta em streaming com teto `MAX_API_JSON_BYTES` (JSON) e `MAX_MARKDOWN_BYTES` (Markdown) — EVIDÊNCIA: `execute` lê por `Response::chunk()` com teto (`MAX_API_JSON_BYTES` para JSON, `MAX_MARKDOWN_BYTES` para Markdown) e confere `Content-Length` antes; corpo do pedido medido antes de enviar (16 MiB)
- [x] 3.1.4 Mapeamento de erro: corpo `{"error": {"code", "message"}}` vira `apiError`; conexão recusada, timeout, corpo que não é o JSON esperado e 405 viram `apiUnavailable` ou mensagem genérica; 302 não é seguido — EVIDÊNCIA: `classify_error`: envelope vira `apiError`; corpo fora do formato vira `apiError` com `code` e `message` vazios (como em `project-api-usage.md`); 3xx e 405, falha de transporte e 2xx que não é o JSON esperado viram `apiUnavailable`
- [x] 3.1.5 Função de divisão em lotes: no máximo `MAX_PATHS_PER_BATCH` caminhos e `MAX_BATCH_BODY_BYTES` de JSON serializado por pedido (medido antes de enviar) — EVIDÊNCIA: `split_batches` (10 000 caminhos e 16 MiB de JSON por lote, com reserva de 16 KiB para os demais campos, ordem preservada)
- [x] 3.1.6 Teste Rust com servidor HTTP simulado em `127.0.0.1:0` (só nos testes): cada rota usada, com os corpos exatos, inclusive `{"engine":"auto","not_processed":true}` e o POST sem corpo — EVIDÊNCIA: `test_http.rs` (servidor `std::net::TcpListener` em `127.0.0.1:0`, sem dependência nova); teste `every_route_uses_the_exact_method_path_and_body` cobre as 15 chamadas, incluindo `{"engine":"auto","not_processed":true}` e o POST de job de documento sem corpo e sem `Content-Type`; Host `127.0.0.1:<porta>` e sem `Origin`
- [x] 3.1.7 Teste Rust: erros 400, 403, 404, 409, 413, 422, 503 e 500, corpo não-JSON, conexão recusada, 302 não seguido, resposta acima do teto, variáveis de proxy do ambiente ignoradas — EVIDÊNCIA: testes `documented_error_statuses_become_api_error_with_the_message_untouched` (400, 403, 404, 409, 413, 422, 503, 500), `error_body_outside_the_format_is_api_error_with_empty_code`, `status_405_and_non_json_success_are_api_unavailable`, `redirect_is_not_followed` (1 pedido só), `connection_refused_is_api_unavailable`, `json_over_the_ceiling_is_api_unavailable_and_markdown_over_it_is_too_large`, `proxy_environment_variables_are_ignored` (HTTP_PROXY/http_proxy/ALL_PROXY apontando para porta morta). Não há teste de timeout: o de requisição é 60 s e não foi simulado
- [x] 3.1.8 Teste Rust: divisão em lotes (10 000 caminhos, 16 MiB, lote final menor) — EVIDÊNCIA: `batches_split_by_count_and_keep_order` (25 000 caminhos → 10 000, 10 000, 5 000) e `batches_split_by_serialized_bytes_below_16_mib` (5 000 caminhos de ~4 000 bytes, cada corpo ≤ 16 MiB, último lote menor)

### 3.2 Comandos de API local e de projetos `[A]`

Ref: FR-003 a FR-009, FR-020; `contracts/commands.md` ("API local", "Projetos").

- [x] 3.2.1 Criar `project_commands.rs` com `check_api` (`GET /health`; sucesso só com 200 e `status` igual a `ok`; nunca rejeita, devolve `reachable: false`) — EVIDÊNCIA: `project_commands.rs` `check_api` (`GET /health`; `health()` exige 200 e `status == "ok"`; nunca rejeita, devolve `reachable: false` e a porta)
- [x] 3.2.2 `list_projects(includeArchived)`, `create_project` (nome vazio ou só espaços → `invalidName` sem chamar a API; o nome é enviado como digitado) e `rename_project` — EVIDÊNCIA: `list_projects`, `create_project`, `rename_project`; `require_name` recusa vazio ou só espaços com `invalidName` sem chamar a API; o nome vai como digitado (teste confere o corpo `  Repetido  `)
- [x] 3.2.3 `archive_project` (devolve `cancelledJobs` a partir de `cancelled_job_ids`) e `unarchive_project`; id `0` → `notFound` sem chamar a API — EVIDÊNCIA: `archive_project` devolve `ArchiveOutcome { project, cancelledJobs }` (novo em `project_model.rs`) e `unarchive_project`; id 0 → `notFound` sem chamada (teste `id_zero_is_not_found_without_calling_the_api`)
- [x] 3.2.4 Registrar os comandos em `generate_handler!` de `lib.rs`; garantir que NÃO existe comando de exclusão de projeto (FR-020) — EVIDÊNCIA: 9 comandos novos registrados em `generate_handler!` de `lib.rs`; teste `commands_exist_only_for_the_allowed_operations` confere que nenhum nome contém delete/remove/cancel/retry/reprocess/engine/history/events/stream
- [x] 3.2.5 Teste Rust com API simulada: cada comando, nome em branco sem chamada, 409 `project_name_taken`, 422, id 0, `cancelledJobs`, `check_api` com API fora — EVIDÊNCIA: testes `check_api_is_reachable_only_with_200_and_status_ok` (inclui API fora), `projects_list_create_rename_archive_unarchive` (`cancelledJobs` = 3), `blank_name_is_invalid_name_without_calling_the_api`, `name_is_sent_as_typed_and_conflicts_and_validation_are_api_errors` (409 `project_name_taken`, 422), `id_zero_is_not_found_without_calling_the_api`; `cargo test` `140 passed; 0 failed`

### 3.3 Comandos `read_project_markdown`, `enqueue_project` e `enqueue_document` `[A]`

Ref: FR-027, FR-028, FR-030, FR-034, FR-035; `contracts/commands.md` ("Árvore e resultado", "Processar"); `contracts/project-api-usage.md` (Jobs, Markdown).

- [x] 3.3.1 `read_project_markdown(documentId)`: `GET /v1/documents/{id}/markdown`; teto de bytes; UTF-8 inválido → `notText`; 404 `no_result` e `not_found`, 403 `path_not_allowed` e 503 `data_dir_unavailable` tratados como definido em 1.4.1 — EVIDÊNCIA: `read_project_markdown_with`: bytes via `markdown_bytes` (teto → `tooLarge`), UTF-8 inválido → `notText`, `is_large` acima de `LARGE_FILE_THRESHOLD_BYTES`; 404 `no_result`/`not_found`, 403 e 503 seguem como `apiError` com o código da API, e a interface os apresenta conforme a tabela de `project-api-usage.md`
- [x] 3.3.2 `enqueue_project(projectId)`: `POST /v1/projects/{id}/jobs` com o corpo exato `{"engine": "auto", "not_processed": true}`; devolver contagens de `enqueued`, `skipped` (com mensagem) e `failed` (com `error_summary`), devolvendo as listas inteiras (a regra de "muitos" de FR-042, 20 itens, é aplicada na interface, em `OperationReport`) — EVIDÊNCIA: `enqueue_project_with` com o corpo fixo `{"engine":"auto","not_processed":true}`; devolve `enqueued` (contagem), `skipped` e `failed` inteiros em camelCase (teste `project_enqueue_sends_the_exact_body_and_returns_the_counts`)
- [x] 3.3.3 `enqueue_document(documentId)`: `POST /v1/documents/{id}/jobs` sem corpo; 503 `broker_unavailable` com `job` NÃO rejeita (devolve `failedToQueue: true` e o `jobStatus` do job falho); 404, 409 `active_job_exists` e 422 viram `apiError` — EVIDÊNCIA: `enqueue_document_with` sem corpo; 503 `broker_unavailable` com `job` devolve `{jobStatus:"failed", failedToQueue:true}`; 404, 409, 422 e 503 sem `job` viram `apiError`
- [x] 3.3.4 Garantir que não existem comandos nem corpos de cancelar, tentar de novo, reprocessar, escolher motor, histórico ou fluxo ao vivo (FR-035) e que `engine` enviado é sempre `"auto"` — EVIDÊNCIA: só os 9 comandos de 3.2/3.3 foram criados; `engine` aparece uma única vez no código de produção, com o valor `auto` (varredura de 3.3.7)
- [x] 3.3.5 Teste Rust com API simulada: corpos exatos de projeto e de documento, contagens, 503 com `job`, 409, 404, 413, 422 — EVIDÊNCIA: testes `project_enqueue_*`, `document_enqueue_*` (corpos exatos, contagens, 503 com `job`, 409, 404, 413, 422, 400); `cargo test` `140 passed; 0 failed`
- [x] 3.3.6 Teste Rust: Markdown acima do teto, UTF-8 inválido, `no_result`, `not_found`, 403, 503 — EVIDÊNCIA: testes `markdown_is_returned_with_size_and_large_flag`, `markdown_invalid_utf8_is_not_text_and_errors_stay_api_errors` (no_result, not_found, 403, 503), `markdown_above_the_ceiling_is_too_large` (teto reduzido por `with_limits_for_test`, sem gerar 50 MB)
- [x] 3.3.7 Teste Rust: varredura que confirma que nenhum módulo do app monta corpo com `engine` diferente de `"auto"` nem rota fora de `project-api-usage.md` — EVIDÊNCIA: `no_module_builds_another_engine_or_a_route_outside_the_usage_contract` lê o código de produção de `src/*.rs`: as rotas literais só existem em `api_client.rs` e são exatamente as 12 de `project-api-usage.md`; o único `engine` é `auto`

---

## FASE 4 - Seleção por token, listagem de PDFs, cópia e registro de fontes

Ref: `research.md` Decisions 3 a 9; FR-010 a FR-019; `contracts/commands.md` ("Adicionar fontes").

### 4.1 Seleções por token e diálogos nativos `[C]`

Ref: FR-010, FR-012, FR-018, FR-019; `research.md` Decisions 3 e 4. Depende de 2.2 (Channel ou plano B).

- [x] 4.1.1 `selection.rs`: seleções pendentes no `AppState`, uso único, no máximo `MAX_PENDING_SELECTIONS` (a mais antiga sai), `selectionId` opaco; a interface recebe só `selectionId`, nomes de exibição e tipos — EVIDÊNCIA: `desktop/src-tauri/src/selection.rs` (`SelectionStore`, uso único, `MAX_PENDING_SELECTIONS`, id opaco `sel-…`); `cargo test`: `183 passed; 0 failed` (selection::tests::selection_is_single_use, at_most_sixteen_pending_and_the_oldest_leaves, ids_are_unique_and_opaque, interface_never_sees_absolute_paths)
- [x] 4.1.2 `pick_source(kind)`: `blocking_pick_folder` ou `blocking_pick_file` com `add_filter("PDF", &["pdf"])`; diálogo cancelado devolve `null` sem erro; `discard_selection` (id desconhecido também devolve `null`) — EVIDÊNCIA: `selection::pick_source` (`blocking_pick_folder`/`add_filter("PDF", &["pdf"])`+`blocking_pick_file`; `None` → `null`) e `discard_selection` (id desconhecido → `null`), registrados em `lib.rs`; compila e `cargo clippy --all-targets` sem warnings; diálogo nativo NÃO exercitado (sem janela gráfica); lógica de descarte coberta por selection::tests::unknown_id_is_expired_and_discard_is_silent
- [x] 4.1.3 `state.rs`: flag de operação em andamento (`operationInProgress`) e destino do canal de arrastar e soltar — EVIDÊNCIA: `state.rs`: `begin_operation()`/`OperationGuard` (liberação no `Drop`), `operation_in_progress()` e `set_drag_drop_channel`/`drag_drop_channel`; testes state::tests::only_one_operation_at_a_time_and_release_on_drop e operation_flag_is_released_when_the_holder_panics passam
- [x] 4.1.4 `lib.rs`: `on_webview_event` tratando `DragDrop` (`Enter`, `Over`, `Drop`, `Leave`); em `Drop` os caminhos viram seleção pendente; `watch_drag_drop` repassa os sinais por `Channel` (ou plano B decidido em 2.2.4) — EVIDÊNCIA PARCIAL: `lib.rs` `on_webview_event` (Enter/Drop/Leave; `Over` ignorado) → `selection::handle_drag_drop`, `watch_drag_drop` guarda o `Channel`; compila contra tauri 2.12.7, clippy limpo, e `drag_drop_without_channel_keeps_nothing` passa. PENDENTE: o evento real do webview e o envio pelo Channel não foram exercitados (sem janela gráfica; a verificação manual fica para a tarefa 9.3) — NÃO EXECUTADO até 2026-11-28 (verificação manual com a janela do app, que só o operador faz; resposta do operador ao block-006: "nao-agora"). Item mantido aberto: não é concluído nem "passou". EXECUTADO na sessão manual de 2026-11-28 e FALHOU: o operador arrastou uma pasta do Finder com o projeto aberto; o cursor do macOS mostrou o selo verde de "+" e, ao soltar, nada aconteceu: sem diálogo de modo, sem fonte registrada. Causa lida no código: `lib.rs` trata o `DragDrop` em `on_webview_event`, mas para a janela principal o `tauri-runtime-wry` 2.12.5 entrega o evento como evento de janela (`WindowEvent::DragDrop`), então o tratador nunca é chamado. Correção registrada em 11.6.1. Item mantido aberto. REPETIDO em 2026-11-29 com a correção da 11.6.1 no `main` (`d18b854`) e PASSOU: o operador arrastou uma pasta e depois um PDF avulso para um projeto aberto, e os dois foram registrados; conferido pela API local: o projeto 2, criado às 12:40:30Z, recebeu a fonte 4 (`folder`, `in_place`, 12:40:45Z, 46 documentos) e a fonte 5 (`file`, `in_place`, 13:27:19Z, 1 documento, arquivo de outra pasta); total de 47 documentos (`GET /v1/projects/2/sources` e `GET /v1/projects/2/documents`). A API não distingue arrastar de escolher pelo diálogo: que as duas fontes vieram de arrasto é relato do operador. Item fechado em 2026-11-29
- [x] 4.1.5 Teste Rust: uso único, limite de 16 com a mais antiga saindo, id desconhecido, itens que não são pasta nem PDF vão para `ignored`; arquivo avulso que é atalho vira o caminho canônico na seleção e atalho para algo que não é arquivo regular `.pdf` vai para `ignored` (FR-046) — EVIDÊNCIA: selection::tests (uso único, limite 16, id desconhecido, items_that_are_not_folder_nor_pdf_go_to_ignored, standalone_shortcut_to_pdf_uses_the_canonical_path, shortcut_to_something_that_is_not_a_regular_pdf_is_ignored, same_canonical_target_enters_once) em árvore temporária: `183 passed; 0 failed`
- [x] 4.1.6 Teste Rust: varredura das assinaturas dos comandos novos confirmando que nenhum recebe caminho absoluto, URL, host ou porta de rede como argumento de operação — EVIDÊNCIA: selection::tests::new_command_signatures_take_no_path_url_host_or_port varre `selection.rs`, `project_commands.rs` (e `add_commands.rs` quando existir) e recusa parâmetro com nome path/url/host/port/uri/dir ou tipo PathBuf/Path/Url; passa

### 4.2 Listagem recursiva de PDFs `[A]`

Ref: FR-010; `research.md` Decision 5; resolução de 1.1.4, 1.1.5 e 1.5.3.

- [x] 4.2.1 `pdf_scan.rs`: canonizar a raiz (`paths::canonical_root`), percorrer com pilha explícita, omitir itens ocultos (nome iniciado por ponto) e aceitar `.pdf` sem diferenciar maiúsculas (`paths::has_extension`) — EVIDÊNCIA: `desktop/src-tauri/src/pdf_scan.rs::scan_pdfs` (raiz por `paths::canonical_root`, pilha explícita, ocultos omitidos, `.pdf` por `paths::has_extension`); teste hidden_items_are_omitted_and_extension_ignores_case passa
- [x] 4.2.2 Atalhos simbólicos (FR-046; decisão do operador, block-003 / dec-030, opção 2): `canonicalize` do destino de cada atalho; seguir só se o caminho canônico do destino estiver dentro da raiz canônica, comparando COMPONENTES (`Path::starts_with`, nunca prefixo de `str`); fora da pasta, quebrado, em ciclo, destino que não é arquivo regular `.pdf` ou oculto → ignorado e contado em `symlinksIgnored`; atalho de pasta para dentro não é descido; conjunto de caminhos canônicos para registrar o PDF alcançado por dois caminhos uma única vez; `has_unsafe_component` sobre o caminho final — EVIDÊNCIA: `pdf_scan::follow_symlink` (destino canônico por `Path::starts_with`, arquivo regular `.pdf`, não oculto; senão `symlinks_ignored`), conjunto `BTreeSet` de canônicos, `paths::has_unsafe_component` (nova) no caminho final; testes shortcut_* e sibling_folder_with_same_prefix_is_outside passam
- [x] 4.2.3 Registrar subpastas sem permissão (caminho relativo) e nomes que não são UTF-8 como ignorados, com contagem, conforme 1.5.3; devolver caminhos absolutos montados a partir da raiz canonizada e dos nomes exatos de `read_dir` (sem normalização Unicode) — EVIDÊNCIA: `pdf_scan.rs`: `inaccessible` (caminho relativo), `utf8_name` conta `non_utf8_skipped`; nomes exatos de `read_dir`; testes unreadable_subfolder_is_reported_with_its_relative_path, non_utf8_names_are_skipped_and_counted (APFS recusou criar arquivo não-UTF-8: a contagem foi testada direto em `utf8_name` com bytes inválidos; a varredura real com esse arquivo não foi exercitada nesta máquina) e empty_folder_and_exact_unicode_names passam
- [x] 4.2.4 Enviar progresso `listing` a cada N itens por callback — EVIDÊNCIA: `scan_pdfs(root, on_progress)` chama o callback a cada `LISTING_PROGRESS_EVERY`=100 itens e no fim; teste progress_is_reported_every_n_items passa
- [x] 4.2.5 Teste Rust: ocultos, `.PDF`, atalho para PDF dentro da pasta (registrado pelo caminho canônico), atalho para fora (não seguido, contado), atalho quebrado, atalho em ciclo, atalho de pasta para dentro, PDF alcançado por dois caminhos (direto e por atalho) registrado uma única vez, pasta irmã de mesmo prefixo (`pasta2` x `pasta`) tratada como fora, atalho para item oculto, subpasta sem permissão, não-UTF-8, pasta vazia, nomes com acentos exatamente como no disco — EVIDÊNCIA: pdf_scan::tests (16 testes): ocultos, `.PDF`, atalho dentro (canônico), fora, quebrado, ciclo, atalho de pasta, PDF por dois caminhos, `pasta2` x `pasta`, atalho oculto, subpasta sem permissão, não-UTF-8 (ver 4.2.3), pasta vazia, acentos exatos: `183 passed; 0 failed`
- [x] 4.2.6a (FR-038) Teste de responsividade da listagem/cópia: o laço de eventos da interface não fica bloqueado por mais de 200 ms `[PROPOSTA]` durante a operação (medir e registrar, sem afirmar valor não medido) — EVIDÊNCIA: copy::tests::async_runtime_stays_responsive_during_listing_and_copy (listagem + cópia de 1000 PDFs de 20 KB em `spawn_blocking`): MEDIDO `maior intervalo do executor 48.875µs ... (3.974216917s)`; mede o executor assíncrono do Tauri, NÃO o laço da interface web (parte da interface fica para a FASE 9)
- [x] 4.2.6 Teste Rust: pasta com 1 000 PDFs em subpastas lista sem erro; medir e registrar o tempo de listagem (parte nativa de SC-002), sem afirmar valor não medido — EVIDÊNCIA: pdf_scan::tests::one_thousand_pdfs_in_subfolders_list_and_the_time_is_measured: 1000 PDFs listados sem erro; MEDIDO (build de teste, APFS, árvore temporária): `MEDICAO 4.2.6: listagem de 1000 PDFs em 3.397083ms` (uma execução, sem afirmar valor geral)

### 4.3 Cópia confinada e sem sobrescrita `[C]`

Ref: FR-002, FR-013 a FR-016, SC-004; `research.md` Decision 6; requisito de 1.5.1.

- [x] 4.3.1 `copy.rs`: canonizar `dataDir` no uso; criar a raiz `<dataDir>/sources/<projectId>`, canonizar e conferir componente a componente; ausente ou inexistente → `dataDirMissing`/`dataDirUnavailable` antes de copiar — EVIDÊNCIA: `desktop/src-tauri/src/copy.rs::prepare_copy_root` (canoniza `dataDir`, cria/confere `sources/<id>` sem atalho, `DataDirMissing`/`DataDirUnavailable` antes de copiar); testes data_dir_missing_or_unavailable_fail_before_anything_is_written e root_is_created_canonical_and_a_shortcut_in_sources_is_refused passam
- [x] 4.3.2 Destino único por operação: pasta em `<raiz>/<nome da pasta>`, arquivo em `<raiz>/<nome do arquivo>`; colisão resolve para `<nome>-2`, `<nome>-3` (pasta com `create_dir`, que falha se existir) — EVIDÊNCIA: `copy::reserve_dir` (`create_dir`) e `numbered` (`<nome>-2`, `a-2.pdf`); testes folder_collision_gets_a_numbered_name_and_nothing_existing_is_touched e numbering_keeps_the_extension passam
- [x] 4.3.3 Escrita de cada arquivo em `.<nome>.artigo2md-partial` com `create_new`, `sync_all` e publicação por `fs::hard_link` (falha com `AlreadyExists` em vez de sobrescrever), removendo o parcial — EVIDÊNCIA: `copy::publish_file` (`.<nome>.artigo2md-partial` com `create_new`, `sync_all`, `fs::hard_link`, remove o parcial); testes file_collision_never_overwrites e failure_in_the_middle_removes_the_partial_and_leaves_no_final_file passam
- [x] 4.3.4 Subpastas do destino criadas uma a uma com `create_dir` com nomes vindos de `read_dir`; o pai é canonizado e conferido sob a raiz da cópia antes de escrever (FR-014) — EVIDÊNCIA: `copy::ensure_subdirs` (`create_dir` por componente `Normal`, recusa symlink, canoniza o pai e confere sob a raiz da cópia); testes a_shortcut_planted_as_a_subfolder_of_the_destination_is_refused e unsafe_components_in_the_relative_path_are_refused_before_touching_the_disk passam
- [x] 4.3.5 Falha no meio: remover o parcial, listar o arquivo como falho com o motivo e seguir; ao iniciar nova cópia, limpar parciais antigos da raiz conforme 1.5.1 — EVIDÊNCIA: `copy_folder` registra `CopyFailure{relative_path, reason}` e segue; `clean_stale_partials` roda no início de `copy_folder`/`copy_file`; testes unreadable_source_is_reported_and_the_copy_continues e stale_partials_are_cleaned_when_a_new_copy_starts passam
- [x] 4.3.6 Teste Rust: bytes idênticos por hash (SC-004), original intacto (hash e mtime antes e depois), colisão de pasta e de arquivo, parcial removido em falha, atalho plantado na raiz da cópia, `dataDir` ausente — EVIDÊNCIA: copy::tests: bytes idênticos (3 MB + 1,2 KB, igualdade byte a byte e FNV-1a), original intacto (bytes/tamanho/mtime), colisão de pasta e de arquivo, parcial removido em falha, atalho plantado na raiz da cópia, `dataDir` ausente: `183 passed; 0 failed`
- [x] 4.3.7 Teste Rust: nenhum arquivo escrito fora de `<dataDir>/sources/<projectId>/` mesmo com nomes hostis vindos de `read_dir` — EVIDÊNCIA: copy::tests::nothing_is_written_outside_the_copy_root_even_with_hostile_names (10 nomes hostis; varredura da árvore temporária confirma que todo arquivo novo está sob `<dataDir>/sources/7/` e as sentinelas fora não mudaram) passa

### 4.4 `add_selection` e `refresh_source` `[A]`

Ref: FR-011, FR-016, FR-017, SC-009; `contracts/commands.md` (passos 1 a 6); `research.md` Decisions 8 e 9.

- [x] 4.4.1 `add_selection`: executar os passos 1 a 6 de `commands.md` por item (projeto ativo via `GET /v1/projects/{id}` → `projectArchived`; conferir `dataDir` se `copied`; listar; copiar; registrar por lotes; somar `created`/`existing`/`rejected`); a seleção é consumida no início; item que é arquivo avulso e atalho: resolver e usar o caminho canônico (FR-046), exigindo arquivo regular `.pdf`, senão vai para `ignored`; o caminho enviado à API e o lido na cópia é o canônico — EVIDÊNCIA: `desktop/src-tauri/src/add_commands.rs::add_selection_with`/`add_selection_run` (GET projeto → `projectArchived`; `prepare_copy_root` se `copied`; lista; copia; registra por lote; soma; seleção consumida no início, depois de reservar a operação); testes folder_in_place_registers_the_canonical_pdfs_in_one_source, standalone_file_and_shortcut_use_the_canonical_path_and_other_items_are_ignored passam
- [x] 4.4.2 Registro em lotes: o primeiro em `POST /v1/projects/{id}/sources` (fonte `file` com `documents = [path]`), os demais em `POST .../sources/{source_id}/documents`; erro da API num lote interrompe só aquele item e mantém os lotes aceitos — EVIDÊNCIA: `add_commands::register` (1º lote `POST .../sources`, demais `POST .../sources/{id}/documents`; erro de lote interrompe só o item e mantém os aceitos); teste more_than_ten_thousand_paths_go_in_batches_and_an_intermediate_failure_keeps_the_accepted_batch_… passa (10 005 caminhos: lotes de 10 000 e 5; com o 2º lote falhando: `created == 10000`, `registered`, `error` = `apiError`)
- [x] 4.4.3 `refresh_source`: ler fontes e documentos, listar de novo só fonte `folder` + `in_place` e enviar apenas caminhos ainda desconhecidos; o `path` vindo da API é tratado como não confiável (absoluto, sem componente vazio, `.` ou `..`) antes de tocar o disco — EVIDÊNCIA: `add_commands::refresh_source_with` (só `folder`+`in_place`; `has_unsafe_component` sobre o `path` da API antes de tocar o disco; envia só caminhos desconhecidos); testes refresh_sends_only_the_new_pdfs_of_an_in_place_folder, refresh_refuses_copied_sources_unknown_ids_and_unsafe_paths_from_the_api passam
- [x] 4.4.4 Progresso por `Channel<OperationProgress>` (`listing`, `copying`, `registering`, com `done` e `total`) ou pelo plano B de 2.2.4; listagem e cópia em `spawn_blocking`; flag `operationInProgress` com liberação garantida em qualquer saída — EVIDÊNCIA: `add_selection`/`refresh_source` recebem `Channel<OperationProgress>` (`channel_progress`); listagem e cópia em `spawn_blocking` (`blocking`); `OperationGuard` libera a flag no `Drop` em qualquer saída (state::tests e operation_in_progress_does_not_consume_the_selection_and_the_flag_is_always_released); eventos `listing`/`copying`/`registering` verificados no callback em folder_in_place_… e copied_folder_…; envio real pelo Channel a uma janela NÃO exercitado (sem janela gráfica; a validação do Channel foi a da tarefa 2.2)
- [x] 4.4.5 Preencher `AddOutcome` com `created`, `existing`, `rejected` (caminho e mensagem), `ignored`, `noPdf`, falhas de cópia e "cópias feitas sem registro" (FR-016) — EVIDÊNCIA: `AddedSource`/`AddOutcome` preenchidos com `created`, `existing`, `rejected` (caminho relativo e mensagem), `ignored`, `noPdf`, `copyFailures`, `copiedUnregistered`, `symlinksIgnored`, `nonUtf8Skipped`, `inaccessible`; teste rejected_paths_do_not_undo_the_accepted_ones e a checagem de que o JSON do outcome não contém o caminho absoluto passam
- [x] 4.4.6 Teste Rust (API simulada e diretórios temporários): pasta no lugar, arquivo avulso, pasta sem PDF (`noPdf`, nada registrado), `rejected` sem desfazer aceitos, segunda adição só com `existing` (SC-009), mais de 10 000 caminhos em lotes — EVIDÊNCIA: add_commands::tests (API simulada em 127.0.0.1 e diretórios temporários): pasta no lugar, arquivo avulso, pasta sem PDF (`noPdf`, nenhum POST), `rejected` sem desfazer aceitos, segunda adição só com `existing` (SC-009), mais de 10 000 caminhos em lotes: `197 passed; 0 failed`
- [x] 4.4.7 Teste Rust: `projectArchived`, `dataDirMissing`, `dataDirUnavailable`, `operationInProgress`, falha de lote intermediário, cópias sem registro após 422, 403 e 503 — EVIDÊNCIA: add_commands::tests: archived_project_and_missing_data_dir_fail_before_touching_the_disk (`projectArchived`, `dataDirMissing`, `dataDirUnavailable`, sem POST e sem criar `sources/`), operation_in_progress_does_not_consume_the_selection_…, falha de lote intermediário, copies_without_registration_are_reported_after_422_403_and_503 (`validation_failed`, `path_not_allowed`, `data_dir_unavailable`; cópias ficam, original intacto) passam
- [x] 4.4.8 Teste Rust: `refresh_source` em fonte copiada devolve `notFound`; `path` inseguro vindo da API é rejeitado; só os PDFs novos são enviados — EVIDÊNCIA: add_commands::tests::refresh_refuses_copied_sources_unknown_ids_and_unsafe_paths_from_the_api (fonte copiada → `notFound`; `path` inseguro → recusado sem GET de documentos) e refresh_sends_only_the_new_pdfs_of_an_in_place_folder (só o PDF novo é enviado) passam

---

## FASE 5 - Árvore do projeto

Ref: FR-022 a FR-026; `research.md` Decision 7; `data-model.md` (`ProjectTree`, `SourceNode`, `TreeNode`).

### 5.1 `project_tree.rs` e `get_project_tree` `[A]`

Ref: FR-022 a FR-026, SC-003; resolução de 1.4.3.

- [x] 5.1.1 Agrupar documentos por `source_id` e calcular o caminho relativo de cada `path` em relação ao `path` da fonte, por componentes; documento fora da fonte vai ao primeiro nível com o nome do arquivo; fonte `file` sem pasta intermediária — EVIDÊNCIA: `desktop/src-tauri/src/project_tree.rs::build_tree` (relativiza por componentes com `Path::strip_prefix`; documento fora da fonte vai ao primeiro nível; fonte `file` sem pasta intermediária); testes relativizes_by_components_…, file_source_has_the_document_at_the_first_level, document_outside_the_source_… passam
- [x] 5.1.2 Ordenar com pastas antes de arquivos, nome sem diferenciar maiúsculas e, no empate, nome exato (mesmo critério de `fs_tree.rs`) — EVIDÊNCIA: `into_nodes` (pastas antes de arquivos; `to_lowercase` e, no empate, nome exato): teste relativizes_by_components_and_orders_folders_first_ignoring_case → `["alfa", "Zeta", "a.pdf", "B.pdf", "b.pdf"]`
- [x] 5.1.3 `try_exists` em `spawn_blocking` (FR-025) só para documento cujo `path` passa na regra de caminho (absoluto, sem componente vazio, `.` ou `..`) e fica sob o `path` da fonte; fora disso não confere o disco e não marca ausente — EVIDÊNCIA: `missing_document_ids` (`try_exists` só para `path` que passa em `has_unsafe_component` e fica sob a fonte; erro de consulta não marca ausente) rodando em `spawn_blocking` dentro de `get_project_tree_with`; testes document_outside_the_source_goes_to_the_first_level_and_is_not_checked_on_disk e missing_on_disk_is_set_only_for_registered_files_that_are_gone passam
- [x] 5.1.4 Identificar cada fonte como "no lugar" ou "copiada" e como pasta ou arquivo; `kind` e `mode` desconhecidos pelo tratamento de 1.4.3 — EVIDÊNCIA: `SourceNode` com `kind`, `mode` crus (desconhecidos passam como texto), `can_refresh = folder && in_place`, `display_name` = último componente; teste unknown_status_kind_and_mode_pass_through_raw passa
- [x] 5.1.5 Comando `get_project_tree`: `GET .../sources` + `GET .../documents`; o IPC leva só nomes e caminhos relativos (a interface nunca recebe caminho absoluto de documento) — EVIDÊNCIA: `project_tree::get_project_tree` registrado em `lib.rs` (`GET .../sources` + `GET .../documents`); teste get_project_tree_calls_sources_then_documents (ordem das duas chamadas, 503 → `apiError`) e tree_for_the_interface_has_no_absolute_paths (o JSON da árvore não contém o caminho absoluto) passam; a varredura de assinaturas (4.1.6) agora inclui `project_tree.rs`
- [x] 5.1.6 Teste Rust: relativização, ordenação, fonte `file`, documento fora da fonte, `missingOnDisk`, `path` inseguro vindo da API, status desconhecido repassado cru — EVIDÊNCIA: project_tree::tests (8 testes): relativização, ordenação, fonte `file`, documento fora da fonte, `missingOnDisk`, `path` inseguro vindo da API (`/dados/a/../b.pdf`, relativo, `/dados/aa/...`), status/kind/mode desconhecidos crus: `205 passed; 0 failed`
- [x] 5.1.7 Teste Rust: 5 000 documentos montam a árvore; medir e registrar o tempo (parte nativa de SC-003), sem afirmar valor não medido — EVIDÊNCIA: project_tree::tests::five_thousand_documents_build_the_tree_and_the_time_is_measured: 5000 documentos montam a árvore; MEDIDO (build de teste, 5000 `try_exists` de arquivos inexistentes): `MEDICAO 5.1.7: 5000 documentos (com 5000 try_exists) em 18.02825ms` (uma execução, sem afirmar valor geral)

---

## FASE 6 - Interface: base (tipos, status, erros, configurações, navegação)

Ref: `plan.md` ("Project Structure"); FR-006, FR-021, FR-023, FR-031; depende das FASES 2 a 5 para o contrato IPC.

### 6.1 Tipos espelho, wrappers de comandos e mensagens `[A]`

Ref: `contracts/commands.md`; `data-model.md` seção 2; FR-031.

- [x] 6.1.1 `desktop/src/lib/types.ts`: tipos espelho dos modelos IPC novos, `ErrorCode` estendido e `View` com "projects" — EVIDÊNCIA: `types.ts`: `ErrorCode` com os 8 códigos novos, `AppError.api`, `View` com "projects", modelos espelho de `project_model.rs`, `ViewerSource`
- [x] 6.1.2 `desktop/src/lib/api.ts`: wrappers de todos os comandos novos, mantendo-o o único ponto de `invoke` — EVIDÊNCIA: `api.ts`: 15 wrappers novos (`Channel` de `@tauri-apps/api/core` em `watchDragDrop`, `addSelection`, `refreshSource`); continua o único ponto de `invoke`
- [x] 6.1.3 `desktop/src/lib/messages.ts`: todos os textos novos em português do Brasil (incluindo os requisitos de 1.2 a 1.5); nenhuma string visível fora desse arquivo — EVIDÊNCIA: `messages.ts`: catálogo `desktop-projects` em português, `apiUnavailableAt` e `progressText`; os componentes novos só usam `messages`
- [x] 6.1.4 Rodar `cargo test` e depois estender `desktop/tests/contract.test.ts` para comparar `types.ts` com as amostras novas de `contract-samples.json` — EVIDÊNCIA: `cargo test` 205 passed; `contract.test.ts` compara `types.ts` com `projectModels` e `projectErrors` de `contract-samples.json` (gerado pelo Rust)
- [x] 6.1.5 Teste: `cd desktop && npm test` verde, incluindo `messages.test.ts` e `contract.test.ts` — EVIDÊNCIA: `npm test` 240 passed (19 arquivos), `npm run build` ok, `tsc --noEmit` sem erros

### 6.2 Status, erros e estado do projeto aberto `[A]`

Ref: FR-006, FR-022, FR-023, SC-005, SC-007; `data-model.md` (tabela de status); `research.md` Decision 11.

- [x] 6.2.1 `desktop/src/lib/project-status.ts`: os seis status (`not_processed`, `pending`, `running`, `succeeded`, `failed`, `cancelled`) → rótulo em português e marca visual que não dependa só de cor; valor desconhecido → "Status desconhecido" — EVIDÊNCIA: `project-status.ts` (rótulo + marca ○ … ▶ ✓ ✗ ⊘ ?)
- [x] 6.2.2 `desktop/src/lib/api-errors.ts`: `AppError` com `apiError` → mensagem por código (a `message` da API é exibida como texto, nunca como HTML); código desconhecido ou corpo inesperado → mensagem genérica em português — EVIDÊNCIA: `api-errors.ts` (`describeError`, `isProjectGone`; `message` só como texto)
- [x] 6.2.3 `desktop/src/lib/projects.svelte.ts`: projeto aberto, contador de geração (resposta de outro projeto ou geração antiga é descartada, FR-022), flag de pedido em andamento, "Mostrar arquivados" e pastas expandidas somente em memória na sessão — EVIDÊNCIA: `projects.svelte.ts` (`ProjectsStore`: tickets de geração, `pending`, `showArchived`, `expanded` em memória, arrastar e soltar)
- [x] 6.2.4 Teste vitest `project-status.test.ts`: os seis status e o desconhecido com rótulo e marca distintos (SC-007) — EVIDÊNCIA: `project-status.test.ts` 3 passed
- [x] 6.2.5 Teste vitest `api-errors.test.ts`: 400, 403, 404, 409, 413, 422, 503, 500, falha de conexão, código desconhecido (SC-005) — EVIDÊNCIA: `api-errors.test.ts`: 400, 403, 404, 409, 413, 422, 503, 500, apiUnavailable, código desconhecido, corpo ausente
- [x] 6.2.6 Teste vitest: descarte de resposta por geração antiga e por troca de projeto — EVIDÊNCIA: `projects-store.test.ts` (troca de projeto e geração antiga) + `project-detail.test.ts` (árvore tardia de projeto anterior descartada)

### 6.3 Configurações, barra lateral e navegação `[A]`

Ref: FR-021, SC-011; `contracts/commands.md` ("Configurações"); resolução de 1.3.2.

- [x] 6.3.1 `settings.svelte.ts` e `SettingsView.svelte`: campo de porta (1 a 65535, padrão 8778), botão que chama `pick_data_dir` e mostra `DataDirInfo.path`, aviso quando a pasta deixou de existir, "Restaurar padrões" — EVIDÊNCIA: `settings.svelte.ts` (`dataDir`, `pickDataDir`) e `SettingsView.svelte` (porta 1 a 65535, pasta de dados, aviso, Restaurar padrões)
- [x] 6.3.2 `Sidebar.svelte` com o item "Projetos" e `App.svelte` com a view `projects`; a tela "Arquivos" continua sem alteração (FR-002) — EVIDÊNCIA: `Sidebar.svelte` (item Projetos) e `App.svelte` (view `projects`, canal de arrastar e soltar); tela Arquivos intacta
- [x] 6.3.3 Usar os estilos e tokens de tema existentes em `desktop/src/styles` para herdar tema e tamanho de texto (1.3.2) — EVIDÊNCIA: estilos novos em `app.css` só com os tokens existentes (`--bg`, `--fg`, `--border`, `--accent`…); aparência e tamanho herdados
- [x] 6.3.4 Teste vitest: `settings.test.ts` com `apiPort` e `dataDir`; `components.test.ts` com o item "Projetos" e regressão da tela "Arquivos" — EVIDÊNCIA: `components.test.ts` e `settings`: item Projetos, regressão de Arquivos, porta e pasta de dados; `npm test` 240 passed (19 arquivos), `npm run build` ok, `tsc --noEmit` sem erros

---

## FASE 7 - Interface: projetos, adicionar fontes e Processar

Ref: US1, US2, US5, US6, US7; FR-003 a FR-009, FR-011 a FR-019, FR-030, FR-034, FR-035.

### 7.1 `ProjectsView` e `ConfirmDialog` `[A]`

Ref: US1; FR-003 a FR-009, FR-020; `spec.md` (cenários US1-1 a US1-8).

- [x] 7.1.1 `ProjectsView.svelte`: ao abrir, `check_api`; se indisponível, mensagem em português com a porta em uso, caminho para "Configurações" e "Tentar de novo", sem bloquear o resto do app (FR-003) — EVIDÊNCIA: `ProjectsView.svelte`: `check_api` ao abrir; indisponível mostra a porta, botão Configurações e Tentar de novo
- [x] 7.1.2 Lista de projetos com estado vazio e ação "Novo projeto" (US1-1) e indicador de carregamento definido em 1.2.2 — EVIDÊNCIA: lista com estado vazio, Novo projeto e 'Carregando projetos…'
- [x] 7.1.3 Criar e renomear: nome vazio ou só espaços recusado antes da API; a mensagem da API é exibida quando recusa (nome já usado, nome longo); a lista não muda em caso de recusa — EVIDÊNCIA: criar e renomear com nome em branco recusado antes da API; mensagem da API exibida; lista inalterada em recusa
- [x] 7.1.4a (FR-041) Foco e teclado do `ConfirmDialog`: foco inicial no primeiro controle, Esc fecha, foco devolvido ao controle que abriu — EVIDÊNCIA: `dialog-focus.ts` (foco inicial, Tab preso, Esc, foco devolvido); teste em `projects-view.test.ts`
- [x] 7.1.4 `ConfirmDialog.svelte`: confirmação de arquivar informando antes que os processamentos não finalizados serão cancelados; depois, mostrar quantos foram cancelados quando a API informar algum — EVIDÊNCIA: `ConfirmDialog.svelte` + aviso de cancelamento e contagem de cancelados
- [x] 7.1.5 "Mostrar arquivados" e desarquivar (recusa por nome em uso mantém o projeto arquivado); projeto arquivado identificado como tal; nenhum controle de exclusão (FR-020) — EVIDÊNCIA: Mostrar arquivados, desarquivar (409 mantém arquivado), marca 'Arquivado', sem controle de exclusão
- [x] 7.1.6 Teste vitest `projects-view.test.ts`: vazio, criar, nome em branco, 409, arquivar com aviso, filtro de arquivados, API indisponível e "Tentar de novo" — EVIDÊNCIA: `projects-view.test.ts` 12 passed

### 7.2 `ProjectDetail`, `ModeDialog` e `OperationReport` `[A]`

Ref: US2, US5, US6; FR-008, FR-011 a FR-019, FR-021; resolução de 1.2.1, 1.2.4, 1.3.1. Depende de 4.1 a 4.4.

- [x] 7.2.1 `ProjectDetail.svelte`: cabeçalho e ações "Adicionar pasta…", "Adicionar arquivo…" e "Atualizar pasta" (só em fonte pasta indicada no lugar, 1.3.1); estado de projeto sem fontes (1.2.1); projeto arquivado sem nenhuma dessas ações (FR-008) — EVIDÊNCIA: `ProjectDetail.svelte`: Adicionar pasta/arquivo, Atualizar pasta só em fonte pasta no lugar, estado sem fontes, arquivado sem ações
- [x] 7.2.2a (FR-041) Foco e teclado do `ModeDialog`: foco inicial no primeiro controle, Enter/Espaço ativa, Esc fecha, foco devolvido; teste vitest — EVIDÊNCIA: `ModeDialog` com foco inicial, Esc e foco devolvido; teste em `project-detail.test.ts`
- [x] 7.2.2 `ModeDialog.svelte`: "Indicar no lugar" e "Copiar para o projeto" sem padrão pré-selecionado (FR-012); cancelar o diálogo descarta a seleção sem mensagem de erro — EVIDÊNCIA: `ModeDialog.svelte` sem modo pré-selecionado; cancelar descarta a seleção sem erro
- [x] 7.2.3 `OperationReport.svelte`: resumo em português de `created`, `existing` ("já estava no projeto"), `rejected` (com a mensagem da API), `ignored`, falhas de cópia e "as cópias feitas ficaram na pasta de dados sem registro" — EVIDÊNCIA: `OperationReport.svelte` (created, existing, rejected, ignored, falhas de cópia, cópias sem registro)
- [x] 7.2.4 Progresso "n de total" por fase a partir do `Channel` (ou do plano B), e ações de adicionar desabilitadas enquanto a operação corre (1.2.4); NÃO oferecer cancelar a operação (depende de ux CHK013, tarefa 10.1) — EVIDÊNCIA: progresso por fase 'n de total' via `Channel`; ações travadas durante a operação; sem controle de cancelar (10.1 em aberto)
- [x] 7.2.5 Cópia sem pasta de dados ou com pasta que não existe mais: explicar em português, oferecer ir a "Configurações" e não copiar (US5-5, US5-10); quando a API recusa o registro da cópia, mostrar a mensagem recebida e sugerir conferir "Configurações" — EVIDÊNCIA: sem pasta de dados utilizável: explica, leva a Configurações e não copia; recusa do registro mostra a mensagem e a dica
- [x] 7.2.6 Área de soltar com destaque durante o arraste (FR-018); soltar sem projeto ativo aberto não registra nada, descarta a seleção e explica o motivo (FR-019) — PARCIAL: lógica de destaque e de descarte coberta por teste com sinais simulados (`project-detail.test.ts`, `projects-store.test.ts`); o evento real de arrastar e soltar do webview segue para a verificação manual da 9.3 (junto com 4.1.4) — NÃO EXECUTADO até 2026-11-28 (verificação manual com a janela do app, que só o operador faz; resposta do operador ao block-006: "nao-agora"). Item mantido aberto: não é concluído nem "passou". EXECUTADO na sessão manual de 2026-11-28 e FALHOU junto com a 4.1.4 (o sinal de arraste não chega ao webview, logo nem o destaque nem o soltar funcionam na janela real). Soltar sem projeto aberto (FR-019) NÃO EXECUTADO, porque depende do mesmo evento. Item mantido aberto. REPETIDO em parte em 2026-11-29: soltar com projeto ativo aberto funcionou para pasta e para PDF avulso (ver 4.1.4). Soltar um arquivo que não é PDF: EXECUTADO e PASSOU; o operador relatou a mensagem "1 ignorados: <nome do arquivo>" na tela, e a API local não tem nenhum documento nem fonte que não seja PDF no projeto 2 (conferido às 14:16Z). Soltar sem projeto ativo aberto (FR-019): EXECUTADO e PASSOU; com a lista de projetos aberta, a tela mostrou "Soltar arquivos só funciona com um projeto ativo aberto. Nada foi registrado." (captura de tela do operador; texto de `messages.dropUnavailable`) e a API local seguiu com as mesmas fontes e contagens nos dois projetos (101 e 47 documentos, conferido às 15:13Z). Destaque durante o arraste (FR-018): o operador relatou que a área de soltar mudou de aparência durante o arraste; é verificação visual, sem captura de tela e sem como conferir pela API. Item fechado em 2026-11-29
- [x] 7.2.7 Teste vitest `project-detail.test.ts`: arquivado sem ações, sem fontes, `ModeDialog` sem padrão, cancelar sem erro, relatório de operação, soltar fora de projeto ativo, ação travada durante a operação — EVIDÊNCIA: `project-detail.test.ts` 20 passed
- [x] 7.2.8 Teste vitest: pasta de dados ausente leva a "Configurações" e nenhum comando de cópia é chamado — EVIDÊNCIA: teste 'copiar sem pasta de dados … não chama nenhum comando de cópia' (`addSelection` não chamado, seleção descartada)

### 7.3 Ação "Processar" na interface `[A]`

Ref: US7; FR-024, FR-030, FR-034, FR-035, SC-010; resolução de 1.1.3 e 1.4.2.

- [x] 7.3.1 "Processar" do projeto: desabilitado, com a explicação "Não há documentos para processar", quando não há documento `not_processed` na última consulta, e desabilitado durante o pedido — EVIDÊNCIA: Processar do projeto desabilitado com 'Não há documentos para processar' e durante o pedido
- [x] 7.3.2 "Processar" por documento só para status `not_processed` e nunca em projeto arquivado; o visualizador sem resultado de um documento `not_processed` também oferece a ação (US4-2) — EVIDÊNCIA: Processar por documento só `not_processed`, nunca em arquivado; visualizador sem resultado também oferece (US4-2)
- [x] 7.3.3 Apresentar em português as contagens de `enqueued`, `skipped` (mensagens recebidas, com a regra de "muitos" de 1.4.2) e `failed` (`error_summary`); no documento, o status do job; no 503 informar que o job ficou falho e pode ser enfileirado de novo — EVIDÊNCIA: contagens enqueued/skipped/failed, limite de 5 itens [PROPOSTA] + 'e mais N'; status do job; 503 com a dica ATUALIZAÇÃO de 2026-11-30: o limite passou a ser de 20 itens (`LIST_LIMIT = 20` em `desktop/src/components/ProjectDetail.svelte`), como manda FR-042; a correção está registrada na tarefa 12.2.1.
- [x] 7.3.4 Após cada ação, reconsultar documentos e atualizar a árvore (FR-024); nenhum pedido é repetido sozinho — EVIDÊNCIA: árvore reconsultada após cada ação; nenhum pedido repetido sozinho
- [x] 7.3.5 Não existe seletor de motor, cancelar, tentar de novo, reprocessar, histórico nem painel de fila (FR-035) — EVIDÊNCIA: teste de ausência de motor, tentar de novo, reprocessar, histórico e fila
- [x] 7.3.6 Teste vitest: habilitado e desabilitado, contagens, botão travado durante o pedido, ausência dos controles proibidos, erros 404, 409 e 503, e corpos de pedido do projeto e do documento conforme SC-010 reescrito — EVIDÊNCIA: `project-detail.test.ts`; os corpos dos pedidos (SC-010) seguem cobertos pelos testes Rust de 3.3, não repetidos aqui

---

## FASE 8 - Interface: árvore do projeto e visualizador de resultado

Ref: US3, US4; FR-022 a FR-029.

### 8.1 `ProjectTree` e `ProjectTreeNode` `[A]`

Requisitos adicionais desta tarefa: indicador "Carregando arquivos…" (FR-037) e rótulos genéricos "Tipo desconhecido"/"Modo desconhecido" para `kind`/`mode` desconhecidos (FR-043), com teste vitest.

Ref: FR-022 a FR-026, SC-003; `research.md` Decision 7; resolução de 1.3.3 e 1.4.3.

- [x] 8.1.1 `ProjectTree.svelte` com uma raiz por fonte, identificada como "no lugar" ou "copiada" e como pasta ou arquivo — EVIDÊNCIA: `ProjectTree.svelte` com raiz por fonte, pasta/arquivo e no lugar/copiada
- [x] 8.1.2 Expandir e recolher sem nova consulta à API; renderizar só os filhos das pastas expandidas, em lotes por quadro de animação (FR-026) — EVIDÊNCIA: expandir sem consulta; filhos só das pastas expandidas, em lotes de 200 por `requestAnimationFrame`
- [x] 8.1.3 `ProjectTreeNode.svelte`: nó de pasta e de PDF com status por `project-status.ts` e, quando `missingOnDisk`, "Arquivo não encontrado no disco" sem esconder o status (FR-025) — EVIDÊNCIA: `ProjectTreeNode.svelte`: status por `project-status.ts` e 'Arquivo não encontrado no disco' sem esconder o status; rótulos 'Tipo desconhecido'/'Modo desconhecido' (FR-043)
- [x] 8.1.4 Consulta ao abrir o projeto e ao acionar "Atualizar"; descartar resposta de projeto anterior e de geração antiga (FR-022, FR-024) — EVIDÊNCIA: consulta ao abrir e em 'Atualizar'; resposta de outro projeto ou de geração antiga descartada (tickets)
- [x] 8.1.5 Navegação por teclado e foco conforme o requisito mínimo de 1.3.3, reaproveitando `tree-nav.ts`; leitor de tela e contraste ficam para 10.3 — EVIDÊNCIA: teclado reaproveitando `tree-nav.ts`
- [x] 8.1.6 Teste vitest `project-tree.test.ts`: expandir sem pedido, ordenação recebida, descarte por troca de projeto, árvore de 5 000 nós (medir e registrar o tempo, sem afirmar valor não medido), estados de status e ausência no disco — EVIDÊNCIA: `project-tree.test.ts`; MEDIDO 5000 nós: primeiro lote 200 nós em 27.9 ms; todos em 840.1 ms (jsdom, nesta máquina, 1 execução)
- [x] 8.1.7a (FR-041) Foco e teclado das ações "Processar" (Enter/Espaço, foco mantido após a ação) de 7.3, com teste vitest — EVIDÊNCIA: teste: botão Processar não abre o documento e o foco volta à árvore
- [x] 8.1.7 Teste vitest: navegação por teclado da árvore (setas, ativação, foco) — EVIDÊNCIA: teste de setas, Home, Enter e Espaço na árvore

### 8.2 `Viewer` no modo `projectResult` `[A]`

Ref: FR-027 a FR-029, FR-002; `research.md` Decision 12; resolução de 1.4.1.

- [x] 8.2.0 (FR-037) Indicador "Abrindo resultado…" enquanto o Markdown carrega, sem bloquear a janela; teste vitest — EVIDÊNCIA: 'Abrindo resultado…' em `Viewer.svelte`; `viewer-project.test.ts`
- [x] 8.2.1 `Viewer.svelte` passa a aceitar a fonte `{ kind: "folder", path }` ou `{ kind: "projectResult", documentId }`; a tela "Arquivos" mantém o comportamento atual — EVIDÊNCIA: `Viewer.svelte` aceita `source` (`folder` | `projectResult`); a prop `path` segue valendo
- [x] 8.2.2 Clique num PDF com `last_result` não nulo → `read_project_markdown` e renderização com tabelas e fórmulas como no `desktop-shell`; "Recarregar" busca de novo o Markdown vigente — EVIDÊNCIA: `read_project_markdown` + renderização; Recarregar busca de novo
- [x] 8.2.3 PDF sem resultado: mostrar que ainda não há resultado e o status atual, sem chamar a leitura do Markdown; se a API responder `no_result` ou `not_found` mesmo assim, mostrar a mensagem correspondente — EVIDÊNCIA: sem resultado: status atual e Processar, sem chamar a leitura; `no_result`/`not_found` mostram a mensagem
- [x] 8.2.4 No Markdown de resultado: imagem relativa mostra "Imagem não disponível para resultados de projetos" sem chamar `read_image`; imagem remota bloqueada; links relativos e externos inativos; HTML bruto como texto; regras de fórmula inválida, arquivo grande e conteúdo que não é texto mantidas — EVIDÊNCIA: imagem relativa → 'Imagem não disponível para resultados de projetos' sem `read_image`; remota bloqueada; links inativos; HTML bruto como texto
- [x] 8.2.5 Mensagens em português para 403 `path_not_allowed`, 503 `data_dir_unavailable` e "Arquivo não encontrado" (1.4.1), sem encerrar o app — EVIDÊNCIA: 403 `path_not_allowed` → 'Arquivo não encontrado', 503 `data_dir_unavailable` → mensagem da API
- [x] 8.2.6 Teste vitest: modo `projectResult` sem pedido quando não há resultado, imagem relativa com aviso, links inativos, HTML bruto como texto, falhas com mensagem em português — EVIDÊNCIA: `viewer-project.test.ts` 12 passed
- [x] 8.2.7 Teste vitest de regressão: a tela "Arquivos" (`FilesView`, `Viewer` em modo `folder`) segue com os mesmos testes verdes — EVIDÊNCIA: `components.test.ts` (FilesView/Viewer modo pasta) verde: `npm test` 240 passed (19 arquivos), `npm run build` ok, `tsc --noEmit` sem erros

---

## FASE 9 - Segurança, integração e qualidade

Ref: FR-001, FR-033, SC-001, SC-006, SC-008; `plan.md` ("Superfície de segurança", "Testes"); `quickstart.md` Cenários 1 a 12. Esta fase NÃO depende da FASE 10.

### 9.1 Rede só em loopback e configuração do webview `[C]`

Ref: FR-001, SC-006; `quickstart.md` Cenário 11; `plan.md` ("Superfície de segurança").

- [x] 9.1.1 `desktop/tests/security-config.test.ts`: CSP e `devCsp` de `tauri.conf.json` sem `connect-src` novo e sem origem remota; `capabilities/default.json` continua com `"permissions": []` — EVIDÊNCIA: `security-config.test.ts`: CSP/devCsp sem connect-src novo nem origem remota; capability `[]`
- [x] 9.1.2 Teste Rust: `ApiClient` só monta `127.0.0.1`, ignora variáveis de proxy do ambiente e não segue 302 (se ainda não coberto em 3.1.7) — EVIDÊNCIA: já coberto por 3.1.7, conferido ponto a ponto em `api_client.rs`: (1) só 127.0.0.1: `base_is_always_loopback_with_the_given_port_only` (o construtor recebe só a porta; base `http://127.0.0.1:{port}`) e `requests_have_loopback_host_and_no_origin`; (2) proxy do ambiente ignorado: `proxy_environment_variables_are_ignored` (HTTP_PROXY/http_proxy/ALL_PROXY apontando para 127.0.0.1:1, chamada ainda funciona); (3) 302 não seguido: `redirect_is_not_followed` (`apiUnavailable` e exatamente 1 pedido recebido). Saída literal: `cargo test --lib -- base_is_always_loopback redirect_is_not_followed proxy_environment_variables requests_have_loopback` → `test result: ok. 4 passed; 0 failed; 0 ignored; 0 measured; 201 filtered out`. Nenhum teste novo foi necessário para esses três pontos
- [x] 9.1.3 Teste: abrir Markdown de resultado com imagem remota e link externo não gera conexão a destino fora de `127.0.0.1` (SC-006) — EVIDÊNCIA: `viewer-project.test.ts`: imagem remota e link externo sem `fetch`, `XMLHttpRequest`, `<img>`, `src` ou `href` (a asserção de rede real fica no 9.1.4, manual)
- [x] 9.1.4 Executar e registrar o procedimento de observação do tráfego numa sessão completa descrito no Cenário 11 do `quickstart.md`, na forma ali definida — NÃO EXECUTADO até 2026-11-28 (verificação manual com a janela do app, que só o operador faz; resposta do operador ao block-006: "nao-agora"). Item mantido aberto: não é concluído nem "passou". EXECUTADO na sessão manual de 2026-11-28 (operador na janela do app, `npm run tauri dev` a partir do `main` em `24ea2a3`; a coordenadora conferiu cada passo pela API local, pelo disco e por observação do processo do app): a observação cobriu a área "Projetos" (criar projeto, indicar pasta, copiar para o projeto, Processar, abrir Markdown, exportar) e está registrada em `docs/specs/desktop-stack-control/tasks.md`, item 11.8.1: 0 conexões para fora do loopback em 6711 amostras de `lsof` (7490 s) e em 14933 linhas de `nettop`; o app só falou com `127.0.0.1` nas portas 8778, 5672 e 5432
- [x] 9.1.5 Conferir cada linha da tabela "Superfície de segurança" do `plan.md` contra um teste ou controle existente e registrar o resultado — EVIDÊNCIA: tabela conferida linha a linha (11 linhas), 2 lacunas achadas e fechadas com teste novo na onda-013; `cargo test` 206 passed e `npm test` 243 passed depois dos testes novos. Detalhe abaixo
  - Auditoria da tabela "Superfície de segurança" do `plan.md` (onda-013), linha a linha:
    1. XSS no Markdown chama comandos → coberta: `markdown.test.ts` e `viewer-project.test.ts` ("HTML bruto aparece como texto"), `sanitize.test.ts` (DOMPurify, `src/lib/sanitize.ts`; `html: false` em `src/lib/markdown.ts:38`); `selection::tests::new_command_signatures_take_no_path_url_host_or_port` e `selection_is_single_use`; sem comando de exclusão: `project_commands::tests::commands_exist_only_for_the_allowed_operations` e, novo nesta onda, `security-config.test.ts` ("nenhum comando registrado no Tauri exclui ou remove dado" e "o cliente HTTP da API não tem rota nem método DELETE").
    2. XSS chama a API direto pelo webview → coberta: `security-config.test.ts` (connect-src inalterado, nenhuma CSP cita 127.0.0.1, capability com `permissions` vazio).
    3. Caminho vindo da API usado no disco → coberta: `paths::has_unsafe_component` usada em `add_commands.rs` e `copy.rs`; `add_commands::tests::refresh_refuses_copied_sources_unknown_ids_and_unsafe_paths_from_the_api`; `project_tree::tests::document_outside_the_source_goes_to_the_first_level_and_is_not_checked_on_disk` e `missing_on_disk_is_set_only_for_registered_files_that_are_gone`; `pdf_scan::tests::shortcut_to_outside_is_not_followed_and_counted`. Risco residual do plan aceito como está escrito (não é controle testável).
    4. `message` da API na interface → LACUNA ACHADA e FECHADA nesta onda: o controle era só convenção (nenhum `{@html}` em `src/`); agora `security-config.test.ts` ("nenhum componente usa {@html}") varre todos os `.svelte`; `api-errors.test.ts` ("a message vai como texto") e `project-tree.test.ts` ("a mensagem de erro aparece como texto") cobrem o comportamento.
    5. SSRF / outro host → coberta: `base_is_always_loopback_with_the_given_port_only`, `redirect_is_not_followed`, `proxy_environment_variables_are_ignored`; `reqwest =0.13.5` com `default-features = false` em `desktop/src-tauri/Cargo.toml` (linha 22).
    6. Exaustão de memória por resposta grande → teto: `api_client::tests::json_over_the_ceiling_is_api_unavailable_and_markdown_over_it_is_too_large`; timeouts: LACUNA ACHADA (controle em `api_client.rs`/`limits.rs`, 2 s de conexão e 60 s por pedido, sem teste) e FECHADA nesta onda por `api_client::tests::a_server_that_never_answers_ends_in_api_unavailable_by_timeout` (construtor `with_timeouts`, usado por `new` com as constantes; o teste usa 300 ms e o pedido termina em `apiUnavailable` antes de 1,4 s).
    7. Path traversal / atalho na cópia → coberta: `copy::tests` `a_shortcut_planted_in_the_copy_root_is_never_followed`, `a_shortcut_planted_as_a_subfolder_of_the_destination_is_refused`, `root_is_created_canonical_and_a_shortcut_in_sources_is_refused`, `nothing_is_written_outside_the_copy_root_even_with_hostile_names`, `unsafe_components_in_the_relative_path_are_refused_before_touching_the_disk`.
    8. Sobrescrita de dado do usuário → coberta: `copy::tests::folder_collision_gets_a_numbered_name_and_nothing_existing_is_touched`, `file_collision_never_overwrites`, `copies_are_byte_identical_and_the_original_is_untouched`.
    9. Vazamento de detalhe técnico → coberta: `error::tests::serializes_with_null_detail`, `commands::tests::logged_errors_keep_technical_text_only_in_the_log`, `project_model::tests::app_error_detail_is_always_null_in_samples`.
    10. Porta apontando para outro serviço → coberta: `api_client::tests::error_body_outside_the_format_is_api_error_with_empty_code`, `status_405_and_non_json_success_are_api_unavailable`; `project_commands::tests::no_module_builds_another_engine_or_a_route_outside_the_usage_contract`.
    11. TOCTOU entre canonizar e escrever → risco aceito por escrito no plan (como no `desktop-shell`), mitigado por `create_new`/`hard_link` (testes da linha 8); não há controle adicional a testar.
    Resultado: 11 de 11 linhas com controle e teste (ou aceite escrito) após fechar as 2 lacunas acima; nenhuma lacuna aberta. Esta é a conferência de controles de código/testes; a observação real do tráfego (9.1.4) segue manual e pendente.

### 9.2 Integração com a stack real (roundtrip) `[A]`

Ref: `quickstart.md` Cenário 12; Princípio IV; FR-033.

- [x] 9.2.1 Criar `desktop/src-tauri/tests/api_roundtrip.rs` atrás de `ARTIGO2MD_STACK=1` (pulado sem a variável) — EVIDÊNCIA: criado `desktop/src-tauri/tests/api_roundtrip.rs`; sem `ARTIGO2MD_STACK=1` os 2 testes retornam cedo com `api_roundtrip pulado: defina ARTIGO2MD_STACK=1 com a stack no ar`. Saída literal: `cargo test --test api_roundtrip` → `test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s` (0,00 s = pulado, NÃO executado contra a stack); `cargo fmt --check` ok; `cargo clippy --all-targets` sem avisos
- [x] 9.2.2 Cobrir criar projeto, registrar fonte no lugar, listar documentos com status e `Processar`, com os contratos reais de `http-api.md` — EVIDÊNCIA: o teste `project_source_documents_and_process_roundtrip_against_the_real_api` cobre, na ordem do Cenário 12: POST /v1/projects (nome único) → POST sources `folder`/`in_place` com 2 PDFs → GET sources e GET documents (todos `not_processed`) → cópia sob `<ARTIGO2MD_DATA_DIR>/sources/<id>/` e POST sources `file`/`copied` → POST jobs `{"engine":"auto","not_processed":true}` (enqueued+skipped+failed = 3 documentos) → archive → unarchive; cada objeto é desserializado nos DTOs de `api_types.rs` e as chaves são conferidas contra `http-api.md`, "Representações" (`Project`, `Source`, `DocumentStatus`, `Job`) e "Fontes e documentos" (`Document`); chave faltando reprova, chave a mais só gera aviso. O segundo teste passa as leituras e o "Processar" pelo `ApiClient` real. Pedidos sem `Origin`. NÃO foi executado contra a stack (ver 9.2.3)
- [x] 9.2.3 Executar com a stack no ar (`stack/up.sh`); se a stack ou o Docker não estiver disponível no ambiente, registrar bloqueio humano e NÃO afirmar que o roundtrip passou — NÃO EXECUTADO na onda-013: `docker ps` mostrou 0 containers `artigo2md` (os containers em execução são de outro projeto) e subir a stack é decisão do operador; ver bloqueio humano desta onda — RESULTADO POSTERIOR (2026-11-28), RELATO DA COORDENADORA REPASSANDO O OPERADOR, NÃO EXECUÇÃO NEM SAÍDA OBSERVADA POR ESTA EXECUÇÃO: executado pela coordenadora no commit c291b39, contra uma stack descartável e não a stack do operador: `launch_stack` de `tests/test_stack_integration.py` com `rebuild_api`, projeto compose `artigo2md-it-aebb8768`, portas livres, senhas geradas e pasta de dados temporária, removida ao final com `down --volumes`. Comando relatado: `cargo test --test api_roundtrip -- --nocapture --test-threads=1` com `ARTIGO2MD_STACK=1`, `ARTIGO2MD_API_PORT` e `ARTIGO2MD_DATA_DIR` da stack de teste. Resultado relatado: `2 passed, 0 failed`. RESSALVA: o teste lê porta e pasta das variáveis de ambiente dele, não da configuração única (`project_config.rs`); portanto não exercita a leitura de porta/pasta pela configuração da infraestrutura. A stack do operador não foi tocada (block-004)
- [x] 9.2.4 Registrar o resultado (passou, falhou ou não executado, com o motivo) — PARCIAL: resultado provisório "não executado", motivo: stack do projeto fora do ar (`docker ps` sem container `artigo2md`); nenhum roundtrip foi afirmado. Fica aberto até o operador subir a stack e a execução registrar passou/falhou. Onda-014: `docker ps` conferido de novo (sem alterar nada): nenhum container do projeto `artigo2md` (`grep -i artigo2md` sem resultado); roundtrip NÃO executado, nada afirmado — RESULTADO POSTERIOR (2026-11-28), RELATO DA COORDENADORA, NÃO OBSERVADO POR ESTA EXECUÇÃO: passou (`2 passed, 0 failed`), contra stack descartável no commit c291b39, com a ressalva da 9.2.3 (porta e pasta vêm das variáveis de ambiente do teste, não da configuração única). O resultado provisório "não executado" acima é histórico (ondas 013 e 014)

### 9.3 Cenários do quickstart e critérios de sucesso `[A]`

Ref: `quickstart.md` Cenários 1 a 10; SC-001, SC-002, SC-003, SC-008.

- [x] 9.3.1 Mapear cada Cenário 1 a 10 a um teste automatizado existente ou a um passo manual, e executar os manuais — EVIDÊNCIA: mapeamento dos Cenários 1 a 10 feito (abaixo); os passos manuais M1 a M7 estão LISTADOS e NÃO foram executados (exigem abrir a janela do app). Parte da tarefa ("executar os manuais") segue aberta — NÃO EXECUTADO até 2026-11-28 (verificação manual com a janela do app, que só o operador faz; resposta do operador ao block-006: "nao-agora"). Item mantido aberto: não é concluído nem "passou". ATUALIZAÇÃO da sessão manual de 2026-11-28 (operador na janela do app, `npm run tauri dev` a partir do `main` em `24ea2a3`; a coordenadora conferiu cada passo pela API local, pelo disco e por observação do processo do app). Passos manuais: M1 (persistência após reabrir o app) NÃO EXECUTADO; M2 EXECUTADO só no caminho feliz ("Adicionar pasta…" pelo diálogo nativo numa pasta real: 46 documentos registrados; a pasta de teste com atalhos e subpasta trancada não foi usada); M3 (árvore de 5 000 documentos) NÃO EXECUTADO; M4 EXECUTADO em parte (Pasta de dados escolhida pelo diálogo nativo e usada pela cópia; persistência após reinício não conferida); M5 EXECUTADO e FALHOU (ver 4.1.4 e 7.2.6); M6 (stack desligada e porta errada) NÃO EXECUTADO; M7 EXECUTADO (ver 9.1.4). Cenários percorridos na janela, conferidos pela API: Cen. 1 só "criar" (renomear, arquivar e desarquivar NÃO EXECUTADOS); Cen. 2 caminho feliz; Cen. 5 árvore com status por arquivo (incluindo "Cancelado"); Cen. 6 Markdown aberto no visualizador; Cen. 7 cópia (fonte `copied`, 24 PDFs em `<Pasta de dados>/sources/1/<pasta>`, nenhum parcial); Cen. 9 "Processar" (46 documentos, todos `succeeded`). Cen. 8 FALHOU. Cen. 3, 4 e 10 NÃO EXECUTADOS na janela. Item mantido aberto. ATUALIZAÇÃO de 2026-11-29: M5 repetido depois da correção da 11.6.1; soltar pasta e PDF avulso com projeto aberto PASSOU (ver 4.1.4); o arquivo que não é PDF foi listado como ignorado e nada foi registrado; soltar sem projeto ativo aberto mostrou a mensagem de ação indisponível e nada foi registrado; o destaque durante o arraste foi relatado pelo operador (ver 7.2.6). M5 e o Cen. 8 ficam completos; os demais passos e cenários não executados seguem como registrado acima. Item mantido aberto. FECHAMENTO em 2026-11-30. Passos percorridos: relato do operador em 2026-11-30, feito em outro Mac (MacBook), com o app instalado ali por ele; a versão do código instalada não foi informada e a coordenadora não tem acesso àquela máquina, então nada disto foi conferido pela API, pelo disco ou por observação do processo. O operador relatou "renomear projeto OK; arquivar OK; desarquiva OK; Atualizar pasta OK" (Cen. 1 completo e Cen. 3). Para M1 e M4 (fechar e reabrir o app, com os projetos na lista e a pasta de dados mantida em "Configurações") e para a primeira metade de M6 e do Cen. 10 (stack parada: aviso de serviços inacessíveis em "Projetos" e tela "Arquivos" funcionando), a coordenadora passou os passos e o operador respondeu que fez os testes e que estão OK, sem descrever o que cada tela mostrou. NÃO EXECUTADOS e fechados sem execução: M3 (árvore de 5 000 documentos na janela real), dispensado pelo operador; Cen. 4 na janela (lotes acima de 10 000), dispensa anunciada pela coordenadora e não contestada; a segunda metade de M6 (porta 9999 com a stack na 8778), que não entrou na lista de passos; e a pasta de teste completa de M2 (atalhos e subpasta trancada). Esses quatro seguem cobertos só pelos testes automatizados do mapa abaixo. Item fechado por decisão do operador de seguir adiante
  - Mapa dos Cenários 1 a 10 (onda-013). A = teste automatizado existente; M = passo manual com a janela do app, LISTADO e NÃO executado:
    - Cen. 1 (projetos): A `projects-view.test.ts` (estado vazio, criar, nome só com espaços sem pedido, 409, renomear, arquivar com aviso e contagem de cancelados, mostrar arquivados, desarquivar recusado) + `project_commands::tests` (`blank_name_is_invalid_name_without_calling_the_api`, `projects_list_create_rename_archive_unarchive`). M1: persistência após fechar e reabrir o app.
    - Cen. 2 (pasta no lugar): A `pdf_scan::tests` (ocultos, extensão sem diferenciar caixa, atalhos, subpasta inacessível, pasta sem PDF), `add_commands::tests::folder_in_place_registers_the_canonical_pdfs_in_one_source`, `folder_without_pdf_registers_nothing`. M2: "Adicionar pasta…" com o diálogo nativo do macOS numa pasta real com `atalho-fora`, `atalho-dentro`, `ref.pdf` e `trancada/`.
    - Cen. 3 (atualizar e idempotência): A `add_commands::tests::refresh_sends_only_the_new_pdfs_of_an_in_place_folder`, `second_addition_reports_only_existing`; `project-detail.test.ts` ("Atualizar pasta" só em fonte no lugar).
    - Cen. 4 (lotes > 10 000): A `add_commands::tests::more_than_ten_thousand_paths_go_in_batches_and_an_intermediate_failure_keeps_the_accepted_batch`; `api_client::tests::batches_split_by_count_and_keep_order` e `batches_split_by_serialized_bytes_below_16_mib`.
    - Cen. 5 (árvore e status): A `project-tree.test.ts`, `project-status.test.ts`, `project_tree::tests`, `projects-store.test.ts` (resposta antiga descartada). M3: SC-003 "conferido manualmente com a stack" (árvore de 5 000 documentos na janela real).
    - Cen. 6 (abrir resultado): A `viewer-project.test.ts` (com e sem resultado, imagem relativa e remota, link externo, 404 `not_found`/`no_result`, Recarregar) + `project_commands::tests::markdown_*`.
    - Cen. 7 (copiar): A `copy::tests` (bytes idênticos, colisão, parcial removido, ilegível, atalho plantado), `add_commands::tests::copied_folder_registers_the_copies_and_leaves_the_original_alone` e `copies_without_registration_are_reported_after_422_403_and_503`, `project-detail.test.ts` (sem pasta de dados, pasta removida, `dataDirUnavailable`). M4: escolher a pasta de dados em Configurações com o diálogo nativo e reiniciar o app (persistência).
    - Cen. 8 (arrastar e soltar): A parte lógica em `selection::tests`, `projects-store.test.ts` e `project-detail.test.ts` (soltar com projeto ativo, arquivado, sem projeto, durante operação). M5 (= 4.1.4 e 7.2.6, fechadas em 2026-11-29): evento real de arrastar e soltar do webview e envio pelo `Channel`, destaque visual.
    - Cen. 9 (Processar): A `project_commands::tests` (`project_enqueue_sends_the_exact_body_and_returns_the_counts`, `document_enqueue_sends_no_body_and_reports_the_job_status`, `document_enqueue_503_with_job_is_not_rejected`), `project-detail.test.ts` (botão desabilitado, contagens, 503, ausência de controle de motor/fila).
    - Cen. 10 (API indisponível): A `projects-view.test.ts` ("API indisponível: mensagem com a porta…"), `api-errors.test.ts`, `api_client::tests::connection_refused_is_api_unavailable` e `a_server_that_never_answers_ends_in_api_unavailable_by_timeout`. M6: stack desligada e porta `9999` com a stack na `8778` na janela real, e a tela "Arquivos" continuando a funcionar.
    - Cen. 11 (rede em loopback): A passos 1 e 2 (`redirect_is_not_followed`, `security-config.test.ts`); M7 = 9.1.4 (observação de conexões com `lsof`/`nettop` numa sessão completa). Cen. 12: ver 9.2.
    - Manuais pendentes do operador, todos com a janela do app: M1 a M7, mais 9.3.4 (SC-001) e a verificação de SC-002 e SC-003 na janela real (item 9.3.2).
- [x] 9.3.2 SC-002 e SC-003: registrar os tempos medidos em 4.2.6, 5.1.7 e 8.1.6 contra os limites 10 s e 3 s; se não atingidos, abrir tarefa de correção em vez de ajustar o critério — EVIDÊNCIA: tempos já medidos, com a condição de cada medida: SC-002 (limite 10 s) — 4.2.6: listagem nativa de 1 000 PDFs em subpastas em 3.397083 ms (build de teste do Rust, APFS, árvore temporária, 1 execução); SC-003 (limite 3 s) — 5.1.7: montagem da árvore com 5 000 documentos e 5 000 `try_exists` em 18.02825 ms (build de teste do Rust, arquivos inexistentes, 1 execução) e 8.1.6: 5 000 nós na interface, primeiro lote de 200 nós em 27.9 ms e todos em 840.1 ms (vitest em jsdom, nesta máquina, 1 execução). Os valores medidos estão abaixo dos limites nas condições medidas, MAS são partes isoladas (nativa e jsdom): NÃO medem o critério na janela real do app (tempo percorrido desde o clique até a árvore visível, no webview do macOS, com a stack e uma pasta/projeto reais). SC-002 e SC-003 NÃO são declarados atendidos; a verificação na janela real fica como passo manual do operador (M3 e a verificação de SC-002 na 9.3.1). Nenhuma medida excedeu o limite, então não há tarefa de correção a abrir
- [x] 9.3.3 SC-008: revisar todas as telas e mensagens e confirmar que 100% do texto visível está em português do Brasil — EVIDÊNCIA: varredura de todo `src/components/*.svelte` (texto de marcação, `aria-label`, `title`, `placeholder`, `alt`; 194 literais/textos examinados junto com `src/lib/messages.ts`, `src/lib/api-errors.ts`, `src/lib/project-status.ts`) por palavras inglesas comuns (script de varredura na onda-013). 17 sinalizações, todas falsos positivos: 10 são manipuladores de evento em atributos (`choose("folder")`, `onSelect("files")` etc., sintaxe em inglês, como manda a regra) e 7 são palavras de uso corrente no português do projeto ("stack", "Status", "Indicar no lugar", "já estavam no projeto", "Arquivo não encontrado no disco"). Nenhum texto visível em outro idioma. Mensagens do Rust vão só ao log local (`AppError.detail = null`) e as da API já vêm em português (`http-api.md`, "Formato"). Limite do método: varredura por palavra-chave e leitura dos literais, não revisão visual da janela; a leitura visual das telas faz parte dos passos manuais do operador
- [x] 9.3.4 SC-001: registrar como verificação manual pendente do operador (pessoa que nunca usou a área "Projetos" cria projeto e indica pasta em até 2 minutos); não declarar cumprida sem execução — NÃO EXECUTADO até 2026-11-28 (verificação manual com a janela do app, que só o operador faz; resposta do operador ao block-006: "nao-agora"). Item mantido aberto: não é concluído nem "passou". Sessão manual de 2026-11-28: NÃO EXECUTADO (a sessão foi feita pelo próprio operador, não por uma pessoa que nunca usou a área). FECHADO SEM EXECUÇÃO em 2026-11-30: o operador dispensou a verificação com uma pessoa que nunca usou a área "Projetos" (resposta "Rápidas agora, resto dispensado" à pergunta da coordenadora, que citava a pessoa nova entre as dispensadas). SC-001 desta feature continua NÃO VERIFICADO; fechar este item não o declara cumprido

### 9.4 Gate final e documentação `[A]`

Ref: Princípio IV; FR-032, FR-033; `desktop/README.md`; gate do operador `uv run pytest`.

- [x] 9.4.1 `cd desktop/src-tauri && cargo test` verde (grava `contract-samples.json`) — EVIDÊNCIA: `cd desktop/src-tauri && cargo test` → `test result: ok. 206 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 5.28s` (lib); `test result: ok. 2 passed; ...` em `tests/api_roundtrip.rs` (pulados sem a stack); o teste de contrato regravou `contract-samples.json`
- [x] 9.4.2 `cd desktop && npm test` verde e `cd desktop && npm run build` sem erro — EVIDÊNCIA: `cd desktop && npm test` → `Test Files  19 passed (19)` / `Tests  243 passed (243)`; `npm run build` → `✓ built in 200ms`, sem erro
- [x] 9.4.3 Gate do operador: `uv run pytest` na raiz verde (Python sem mudança) — EVIDÊNCIA: `gate-verify.sh run` (`uv run pytest`, após `uv sync --extra dev --extra queue`, sem `--extra pymupdf`) → `gate=pass exit=0 wave=onda-013` e `============= 1610 passed, 94 skipped, 1 warning in 68.13s (0:01:08) ============` (94 pulados; o motivo de cada um não foi levantado nesta onda — o `--extra pymupdf` não foi instalado, então os testes que dependem dele estão entre os pulados, conforme instrução do operador)
- [x] 9.4.4 `cargo audit` (em `desktop/src-tauri`) e `npm audit` (em `desktop`), conforme `desktop/README.md`; registrar achados; se uma das ferramentas não estiver instalada, registrar o fato sem afirmar resultado — EVIDÊNCIA: `cargo audit`: sem vulnerabilidade listada, 3 avisos permitidos (chrono e proc-macro-error sem manutenção; glib com unsoundness); `npm audit`: 2 low (katex GHSA-238p-pmpm-9mq7 na cópia aninhada de @vscode/markdown-it-katex, sem correção disponível, já documentada no README)
- [x] 9.4.5 Atualizar `desktop/README.md` (nova área "Projetos", dependência `reqwest`, licenças registradas em 2.1, ordem dos testes) — EVIDÊNCIA: `desktop/README.md` atualizado: descrição e aviso de rede (a área "Projetos" usa só 127.0.0.1 via núcleo Rust), nova seção `Área "Projetos"`, dependência `reqwest =0.13.5` e as licenças da 2.1 (já presentes, conferidas), ordem dos testes (cargo test, npm test, npm run build; gate `uv run pytest`) e como rodar o roundtrip com `ARTIGO2MD_STACK=1`, `ARTIGO2MD_DATA_DIR` e `ARTIGO2MD_API_PORT`
- [x] 9.4.6 Registrar no relatório final a lista das tarefas da FASE 10 ainda abertas e dos 7 itens `{humano}` sem resposta, sem tratá-los como cumpridos — EVIDÊNCIA: registro (onda-013), sem tratar nada como cumprido: FASE 10 inteira aberta — 30 subtarefas, todas `[ ]`: 10.1 (cancelar cópia/listagem, ux CHK013) 10.1.1 a 10.1.5; 10.2 (persistência de pastas expandidas e "Mostrar arquivados", ux CHK018) 10.2.1 a 10.2.5; 10.3 (nível de acessibilidade, ux CHK022) 10.3.1 a 10.3.4; 10.4 (acabamento visual e densidade, ux CHK027) 10.4.1 a 10.4.4; 10.5 (pasta de dados divergente da stack, api CHK021) 10.5.1 a 10.5.4; 10.6 (aceite do risco residual de segurança, security CHK007) 10.6.1 a 10.6.4; 10.7 (política do log local, security CHK020) 10.7.1 a 10.7.4. Os 7 itens `{humano}` sem resposta do operador: ux CHK013, ux CHK018, ux CHK022, ux CHK027, api CHK021, security CHK007, security CHK020. Também abertos na FASE 9: 9.1.4, 9.2.3, 9.2.4 `[~]`, 9.3.1 `[~]`, 9.3.4; e `[~]` da FASE 4/7: 4.1.4 e 7.2.6

---

## FASE 10 - Itens dependentes de decisão humana

Cada tarefa abaixo só pode ser executada depois que o operador responder ao item indicado. Primeiro passo de cada uma: ler `bloqueios.sh list`; se o item não foi respondido, registrar o bloqueio humano (`bloqueios.sh register`) com opções e recomendação e PARAR a tarefa, sem decidir. Nenhuma tarefa das FASES 1 a 9 depende desta fase.

### 10.1 Cancelar cópia ou listagem em andamento `[M]` — DEPENDE DE ux CHK013

Ref: `checklists/ux.md` CHK013; FR-016, FR-017; afeta 4.3, 4.4 e 7.2.

- [x] 10.1.1 Confirmar a resposta do operador; se ausente, registrar o bloqueio humano e parar — RESPONDIDO: block-004 / dec-042 (incluir o cancelamento)
- [x] 10.1.2 Se a resposta for "fora do escopo": registrar a exclusão na spec (seção de escopo) e fechar sem código — NÃO APLICÁVEL: a resposta foi "incluir" (dec-042), não "fora do escopo"
- [x] 10.1.3 Se a resposta for "incluir": especificar o requisito e o cenário na spec e definir `cancel_operation` em `contracts/commands.md` como `[PROPOSTA]`, com a semântica de arquivos parciais de FR-016 — EVIDÊNCIA: `spec.md` FR-047, US5-12 a US5-14 e SC-012; `contracts/commands.md` define `cancel_operation` como `[PROPOSTA]` com a semântica de FR-016 (cópias completas ficam sem registro, parcial removido, nada registrado); `data-model.md` ganha `cancelled` em `AddOutcome` e `AddedSource`; `plan.md` (mapa FR e seção de cancelamento)
- [x] 10.1.4 Implementar o cancelamento em `pdf_scan.rs` e `copy.rs` (cancelar no meio remove o parcial e não registra) e o botão em `OperationReport.svelte` — EVIDÊNCIA: `cancel.rs` (`CancelToken`), `state.rs` (`request_cancel`; `begin_operation` rearma), `pdf_scan.rs` (`scan_pdfs_cancellable`), `copy.rs` (`copy_folder_cancellable`, `copy_file_cancellable`, cópia em blocos de 64 KiB, `remove_empty_dirs`), `add_commands.rs` (`cancel_operation`, `cancelled` em `AddedSource`/`AddOutcome`), `lib.rs` (registro do comando), `api.ts` (`cancelOperation`), `ProjectDetail.svelte` (botão "Cancelar operação" na faixa de operação, só em listagem e cópia) e `OperationReport.svelte` (aviso "Operação cancelada"). Desvio declarado: o botão fica na faixa de operação em andamento do `ProjectDetail`, porque o `OperationReport` só existe depois que a operação termina; o relatório mostra o resultado do cancelamento
- [x] 10.1.5 Teste Rust (cancelar durante a cópia: sem parcial, sem registro) e teste vitest (botão visível só durante a operação) — EVIDÊNCIA: Rust (`copy::tests`: `cancel_in_the_middle_of_a_file_removes_the_partial_and_leaves_no_final_file`, `cancel_between_files_keeps_the_completed_copy_and_never_starts_the_next`, `cancel_before_the_first_file_leaves_nothing_in_the_copy_root`; `add_commands::tests`: `cancel_during_the_copy_leaves_no_partial_registers_nothing_and_keeps_the_origin`, `cancel_during_the_listing_registers_nothing_and_the_next_operation_runs_normally`, `cancel_keeps_the_items_already_registered_and_skips_the_next_ones`, `cancel_while_refreshing_a_folder_registers_nothing`; `state::tests::cancel_request_needs_a_running_operation_and_is_rearmed_by_the_next_one` cobre o no-op sem operação; `cancel::tests`) e vitest (`project-detail.test.ts`: botão só durante listagem e cópia, some em `registering` e ao terminar, `Cancelando…` desabilitado, relatório `Operação cancelada`, trava liberada, `Atualizar pasta` cancelável, `Processar` sem botão). Saídas literais (onda-014): `cargo fmt --check` ok; `cargo clippy --all-targets` sem avisos; `cargo test` → `test result: ok. 217 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 5.59s` (lib) e `test result: ok. 2 passed; ...` em `tests/api_roundtrip.rs` (pulados sem a stack); `npm test` → `Test Files  19 passed (19)` / `Tests  245 passed (245)`; `npm run build` → `✓ built in 221ms`; gate `uv run pytest` via `gate-verify.sh run` → `gate=pass exit=0 wave=onda-014` e `1610 passed, 94 skipped, 1 warning in 53.44s`

### 10.2 Persistência de pastas expandidas e de "Mostrar arquivados" `[M]` — DEPENDE DE ux CHK018

Ref: `checklists/ux.md` CHK018; afeta 6.2.3, 7.1.5, 8.1 e o `settings.json` (2.4).

- [x] 10.2.1 Confirmar a resposta do operador; se ausente, registrar o bloqueio humano e parar — RESPONDIDO: block-004 / dec-043
- [x] 10.2.2 Se "não persistir": registrar na spec que esse estado vale só na sessão e fechar sem código — EVIDÊNCIA: FR-049 e Clarifications (Session 2026-11-27) em `spec.md`; `ux.md` CHK018 marcado `[x]`; nenhum código (`projects.svelte.ts` já guarda o estado só em memória)
- [x] 10.2.3 Se "persistir": definir na spec quais estados e o escopo (por projeto ou global); como isso muda o esquema de `settings.json`, abrir a mudança para `schemaVersion: 3` com migração de v2, marcada `[PROPOSTA]` — NÃO APLICÁVEL: resposta do operador dec-043 (não persistir); fechada sem código
- [x] 10.2.4 Implementar a persistência em `settings.rs` e `settings.svelte.ts`, sem aceitar caminho nem valor da interface além dos permitidos — NÃO APLICÁVEL: resposta do operador dec-043 (não persistir); fechada sem código
- [x] 10.2.5 Teste Rust (migração v2 para v3, `deny_unknown_fields`) e teste vitest (estado restaurado ao reabrir) — NÃO APLICÁVEL: resposta do operador dec-043 (não persistir); fechada sem código

### 10.3 Nível de acessibilidade além de teclado e foco `[M]` — DEPENDE DE ux CHK022

Ref: `checklists/ux.md` CHK022; complementa 1.3.3 e 8.1.5.

- [x] 10.3.1 Confirmar a resposta do operador (leitor de tela, contraste mínimo); se ausente, registrar o bloqueio humano e parar — RESPONDIDO: block-004 / dec-044
- [x] 10.3.2 Escrever na spec os requisitos de leitor de tela e contraste conforme a resposta, citando-a — EVIDÊNCIA: FR-050 em `spec.md` cita dec-044 (manter o nível atual); `ux.md` CHK022 marcado `[x]`
- [x] 10.3.3 Aplicar papéis e rótulos acessíveis nos componentes da FASE 7 e 8 e ajustar contraste dos estados de status conforme o nível decidido — NÃO APLICÁVEL: resposta do operador dec-044 (manter o nível atual); fechada sem código
- [x] 10.3.4 Teste vitest dos atributos de acessibilidade aplicados nos componentes novos — NÃO APLICÁVEL: resposta do operador dec-044 (manter o nível atual); fechada sem código

### 10.4 Acabamento visual e densidade da árvore `[M]` — DEPENDE DE ux CHK027

Ref: `checklists/ux.md` CHK027; afeta 8.1 (SC-003, FR-026).

- [x] 10.4.1 Confirmar a resposta do operador (apetite de acabamento: animações, densidade com milhares de nós); se ausente, registrar o bloqueio humano e parar — RESPONDIDO: block-004 / dec-045
- [x] 10.4.2 Escrever na spec o nível de acabamento decidido, sem alterar os limites numéricos de SC-003 — EVIDÊNCIA: FR-051 em `spec.md` cita dec-045 (acabamento como está, limites de SC-003 inalterados); `ux.md` CHK027 marcado `[x]`
- [x] 10.4.3 Implementar os ajustes visuais e de densidade conforme a resposta, mantendo SC-003 e FR-026 — NÃO APLICÁVEL: resposta do operador dec-045 (manter o acabamento); fechada sem código
- [x] 10.4.4 Teste vitest e nova medição da árvore de 5 000 nós registrada (sem afirmar valor não medido) — NÃO APLICÁVEL: resposta do operador dec-045 (manter o acabamento); fechada sem código

### 10.5 Recuperação quando a pasta de dados diverge da stack `[M]` — DEPENDE DE api CHK021

Ref: `checklists/api.md` CHK021; baseline em 7.2.5; FR-021, FR-016.

- [x] 10.5.1 Confirmar a resposta do operador; se ausente, registrar o bloqueio humano e parar — RESPONDIDO: block-004 / dec-046
- [x] 10.5.2 Se a orientação atual ("conferir Configurações") bastar: registrar o aceite na spec e fechar sem código — EVIDÊNCIA: FR-052 em `spec.md` registra o aceite (dec-046); `api.md` CHK021 marcado `[x]`
- [x] 10.5.3 Se não bastar: especificar a recuperação desejada na spec, usando só contratos que a `project-api` expõe (nenhuma rota nova é suposta); se exigir rota que não existe, registrar como lacuna e bloqueio humano — NÃO APLICÁVEL: resposta do operador dec-046 (a orientação atual basta); fechada sem código
- [x] 10.5.4 Implementar e testar a recuperação conforme a especificação aprovada (teste Rust e teste vitest) — NÃO APLICÁVEL: resposta do operador dec-046 (a orientação atual basta); fechada sem código

### 10.6 Aceite do risco residual de segurança do plan `[C]` — DEPENDE DE security CHK007

Ref: `checklists/security.md` CHK007; `plan.md` ("Superfície de segurança", linhas do serviço hostil na porta e do TOCTOU).

- [x] 10.6.1 Confirmar a resposta do operador; se ausente, registrar o bloqueio humano apresentando os dois riscos residuais e as opções, e parar — RESPONDIDO: block-004 / dec-047
- [x] 10.6.2 Se aceito: registrar o aceite, com quem e quando, no `plan.md` — EVIDÊNCIA: `plan.md`, seção "Aceite do risco residual (security CHK007)": aceito pelo operador em 2026-11-27 (dec-047), sem nome de pessoa
- [x] 10.6.3 Se não aceito: definir a mitigação adicional escolhida, atualizar `plan.md` e abrir tarefa de implementação com subtarefa de teste — NÃO APLICÁVEL: resposta do operador dec-047 (risco aceito); fechada sem código
- [x] 10.6.4 Atualizar `checklists/security.md` CHK007 conforme a resposta, com citação — EVIDÊNCIA: `checklists/security.md` CHK007 marcado `[x]` com citação de block-004 / dec-047

### 10.7 Política do log local `[M]` — DEPENDE DE security CHK020

Ref: `checklists/security.md` CHK020; `log.rs`; comportamento interino em 2.3.6.

- [x] 10.7.1 Confirmar a resposta do operador (conteúdo permitido e retenção do log local); se ausente, registrar o bloqueio humano e parar — RESPONDIDO: block-004 / dec-048 (log mínimo)
- [x] 10.7.2 Escrever na spec o conteúdo permitido e a retenção, citando a resposta — EVIDÊNCIA: `spec.md` FR-048 (conteúdo permitido: código, status, código da API validado, contagens; retenção real de `log.rs`: rotação acima de 1 000 000 de bytes para `artigo2md.log.1`, no máximo 2 arquivos, permissão `0600`, sem prazo por tempo) e Clarifications (Session 2026-11-27); `plan.md`; `security.md` CHK020 marcado `[x]`
- [x] 10.7.3 Ajustar o uso de `log.rs` nos módulos novos à política decidida (substituindo o comportamento interino de 2.3.6) — EVIDÊNCIA: auditoria dos `AppError::new` dos módulos novos (`api_client.rs`, `copy.rs`, `add_commands.rs`, `project_commands.rs`, `pdf_scan.rs`, `paths.rs`, `data_dir.rs`, `selection.rs`, `project_tree.rs`): os detalhes são texto fixo ou a mensagem do SO (`io::Error`), sem caminho; a única entrada externa era o código de erro da API, agora validado por `loggable_code` em `error.rs` (`[A-Za-z0-9_]{0,64}`, senão `invalid`). Teste `error::tests::log_detail_keeps_only_a_well_formed_api_code`
- [x] 10.7.4 Teste Rust: o log não contém o que a política proíbe (caminhos de PDFs, `message` da API) — EVIDÊNCIA: `add_commands::tests::the_log_never_holds_a_pdf_path_nor_the_api_message` (erros reais de API com caminho e `message` reconhecíveis, pasta de dados inexistente, fonte com caminho inseguro, seleção usada: o log não contém caminho de PDF/pasta, `.pdf`, nem a `message`, e contém só `apiError status=… code=…`, `projectArchived` e `selectionExpired`). Saída literal (onda-014): mesmos resultados do teste acima (217 passed no `cargo test`)

---

## FASE 11 - Integração com a desktop-stack-control e configuração única

Decisão do operador dec-052 (2026-11-27, resposta ao block-005): trazer a `desktop-stack-control` (`origin/desktop-stack-control`, e99b0e3, PR #13) para esta branch por `git merge` (sem rebase, sem force-push) e unificar a configuração: existe UMA Pasta de dados (`dataDir` de `stack-settings.json`, espelho de `ARTIGO2MD_DATA_DIR` do `stack/.env`) e a porta da API vem de `ARTIGO2MD_API_PORT` do `stack/.env`. Isto SUBSTITUI a decisão do block-001/dec-009 (configuração própria, sem ler o `stack/.env`).

> **Nota (2026-11-28)**: as tarefas anteriores deste arquivo que citam o desenho antigo (`apiPort`/`dataDir` no `settings.json` v2, `pick_data_dir` próprio, campos de porta e pasta em "Configurações", códigos `dataDirMissing`, `invalidPort`, `invalidDataDir`, estado "pasta não configurada") são HISTÓRICO e foram SUBSTITUÍDAS pela dec-052 (configuração única), pela dec-054 (implementação da configuração única por `project_config.rs`) e pela dec-057 (decisão do operador de 2026-11-28 sobre FR-021: a regra implementada é aceita, a cópia é recusada com `dataDirUnavailable` quando a pasta de dados não existe, não é diretório ou tem o caminho vazio, no lugar de recusar "sem pasta configurada"). Não foram reescritas.

### 11.1 Merge e unificação do núcleo Rust `[C]`

- [x] 11.1.1 `git merge --no-ff --no-commit origin/desktop-stack-control`; resolver os conflitos preservando as duas features (README, Cargo.toml/Cargo.lock, error.rs, lib.rs, App.svelte, api.ts, messages.ts, types.ts, app.css, components.test.ts) — EVIDÊNCIA: `grep -rn '<<<<<<<' desktop` vazio; Cargo.lock só ganhou `libc` na dependência do app (resolvido offline)
- [x] 11.1.2 Novo `project_config.rs` (`load(&StackContext)`, `client_for`) lendo pasta e porta por `stack::config::get_stack_settings` (porta = `ports.api` ou `DEFAULT_API_PORT` sem `.env`); `project_commands`, `project_tree` e `add_commands` passam a receber `State<StackContext>` — EVIDÊNCIA: `cargo test`: 439 passed (inclui `project_config::tests::*`)
- [x] 11.1.3 Remover `dataDir`/`apiPort` do `settings.json` (volta ao `schemaVersion` 1, sem migração v1→v2), o `data_dir.rs` próprio, o `pick_data_dir` próprio, `DataDirInfo`/`PickDataDirResponse`/`ResetSettingsResponse` e os códigos `dataDirMissing`, `invalidPort`, `invalidDataDir` — testes removidos só por isso: `startup_exposes_data_dir_info_with_availability`, `refused_data_dir_keeps_the_previous_one`, `reset_clears_data_dir_and_returns_it_null`, a migração v1→v2 e a validação de porta de `settings.rs`, e a asserção `DataDirMissing` de `copy.rs`/`add_commands.rs` (viram `dataDirUnavailable` para pasta vazia)
- [x] 11.1.4 `prepare_copy_root` recebe `&str` (pasta sempre preenchida pela infraestrutura); pasta inexistente ou não-diretório segue recusando a cópia com `dataDirUnavailable` antes de copiar — EVIDÊNCIA: testes de `copy.rs` e `add_commands.rs` verdes

### 11.2 Interface e testes `[A]`

- [x] 11.2.1 `SettingsView` volta à versão da stack-control (sem campo de porta nem de pasta próprios; a pasta e a porta ficam em Configurações > Infraestrutura); `settings.svelte.ts` e `settings.test.ts` voltam à base do shell; `ProjectDetail` deixa de pré-checar a pasta (o núcleo recusa) e cita a porta de `check_api`; `progressText` de projetos vira `addProgressText`; `operationInProgress` é compartilhado e a área "Projetos" mostra o texto de adicionar via `describeError`
- [x] 11.2.2 Testes de interface ajustados à barra lateral com 4 entradas (Arquivos, Infraestrutura, Projetos, Configurações) e ao contrato sem `apiPort`/`dataDir`; removido o bloco "SettingsView: porta e pasta de dados" (comportamento removido pela dec-052) — EVIDÊNCIA: `npm test`: 22 files, 370 passed; `npm run build` ok; `npx tsc --noEmit` exit 0

### 11.3 Documentação `[A]`

- [x] 11.3.1 Atualizar spec, plan, research, data-model, quickstart, contratos e checklists da `desktop-projects` para a configuração única, registrando que o block-001/dec-009 foi substituído pela dec-052 (2026-11-27); nada em `docs/specs/desktop-stack-control/` foi editado

### 11.4 Gate do merge `[C]`

- [x] 11.4.1 Gate verde: `cargo test` 439 passed; `npm test` 370 passed; `npm run build` ok; `npx tsc --noEmit` exit 0; `uv run --frozen --extra dev --extra queue --extra pymupdf pytest -q`: 1646 passed, 96 skipped; `gate-verify.sh run`: `gate=pass exit=0 wave=onda-015`
- [x] 11.4.2 Concluir o commit do merge localmente (stage explícito, sem `.claude/` nem `.mcp.json`; sem push) — EVIDÊNCIA: o commit `c291b39` ("Merge da desktop-stack-control (e99b0e3) em desktop-projects, com configuração única") existe: `git cat-file -t c291b39` → `commit`; feito pela coordenadora, que também empurrou a branch (PR 14 aberto, CI verde, segundo o operador); HEAD atual `604a93b` (merge de `origin/main`, `git diff c291b39 HEAD` vazio)
- [x] 11.4.3 Verificações manuais das DUAS features numa sessão só (bloqueio humano): pendentes da `desktop-projects` 4.1.4, 7.2.6, 9.1.4, 9.2.3, 9.2.4, 9.3.1, 9.3.4 e o cancelamento FR-047, mais as pendências manuais da `desktop-stack-control` — NÃO EXECUTADO até 2026-11-28 (verificação manual com a janela do app, que só o operador faz; resposta do operador ao block-006: "nao-agora"). Item mantido aberto: não é concluído nem "passou". Desta lista, 9.2.3 e 9.2.4 foram executados pela coordenadora (ver acima); ficam abertos os demais, e as pendências manuais da `desktop-stack-control` (itens 11.2.1, 11.8.1, 11.8.2 e 11.8.4 de lá: NÃO EXECUTADO) continuam fora desta feature e `docs/specs/desktop-stack-control/` não foi editado. ATUALIZAÇÃO: a sessão manual única aconteceu em 2026-11-28. Resultado por item: 9.1.4, 11.5.1 e 11.5.2 passaram; 4.1.4 e 7.2.6 FALHARAM (arrastar e soltar; correção em 11.6.1); 9.3.1 parcial; 9.3.4 NÃO EXECUTADO. Da `desktop-stack-control`: 11.8.1 e 11.8.2 passaram, 11.8.4 parcial, 11.2.1 NÃO EXECUTADO, e três defeitos foram registrados lá (11.9.1 a 11.9.3). Item mantido aberto enquanto houver item falho ou não executado. ATUALIZAÇÃO de 2026-11-29: 4.1.4 passou no reteste (pasta e PDF avulso arrastados para um projeto aberto); 7.2.6 também passou e foi fechada no mesmo dia. Item mantido aberto pelos demais itens não executados. FECHAMENTO em 2026-11-30: as verificações manuais das duas features ficaram como registrado em 9.3.1 e 9.3.4 desta feature e em 11.2.1, 11.8.4 e 11.9.1 da `desktop-stack-control`: parte executada nas sessões de 2026-11-28 e 2026-11-29 com conferência pela API, parte relatada pelo operador em 2026-11-30 sem conferência, parte dispensada por ele. Não houve uma sessão única. Item fechado por decisão do operador

### 11.5 Verificações manuais abertas por decisão do operador (block-006) `[A]`

Resposta do operador ao block-006 (2026-11-28): "nao-agora" para a sessão manual com a janela do app. Nenhum item abaixo foi executado até 2026-11-28; nenhum pode ser marcado como concluído sem execução.

- [x] 11.5.1 Cancelamento de cópia/listagem (FR-047) com a janela do app: iniciar uma cópia grande, clicar em "Cancelar operação" e conferir que não sobra parcial na pasta de dados e nada é registrado — NÃO EXECUTADO até 2026-11-28 (só o operador, com a janela). A lógica está coberta por testes automatizados (10.1.5), mas a verificação na janela real não foi feita. EXECUTADO na sessão manual de 2026-11-28: cópia de uma pasta cancelada no meio por "Cancelar operação". Conferido pela API e pelo disco: nenhuma fonte nem documento novo registrado, nenhum arquivo `.artigo2md-partial` na Pasta de dados, 1 PDF já copiado por inteiro ficou na pasta sem registro, e a tela mostrou "Cancelada: nada deste item foi registrado" e "As cópias feitas ficaram na pasta de dados sem registro.", como pede o FR-047. Observação de usabilidade em 11.6
- [x] 11.5.2 Confirmação manual de que a área "Projetos" copia para a Pasta de dados única da tela "Infraestrutura" (dec-052; SC-011): escolher a pasta em "Configurações" > "Infraestrutura", copiar uma pasta no projeto e conferir `<Pasta de dados>/sources/<id>/` — NÃO EXECUTADO até 2026-11-28 (só o operador, com a janela). Cobertura automatizada existente: `project_config::tests` e `copy::tests`; o roundtrip relatado em 9.2.3 lê pasta e porta das variáveis de ambiente do teste e não prova esta confirmação. EXECUTADO na sessão manual de 2026-11-28: com a Pasta de dados escolhida em "Configurações" > "Infraestrutura", "Copiar para o projeto" criou a fonte 3 (`copied`) em `<Pasta de dados>/sources/1/<pasta>` com 24 PDFs, a mesma pasta gravada em `stack-settings.json` (`dataDir`) e no `stack/.env` (`ARTIGO2MD_DATA_DIR`). SC-011 confirmado nesta sessão

### 11.6 Defeitos encontrados na sessão manual de 2026-11-28 `[A]`

Ref: sessão manual de 2026-11-28 (itens 4.1.4, 7.2.6, 9.3.1, 11.5.1). O estado da correção está no próprio item.

- [x] 11.6.1 Arrastar e soltar não funciona na janela real (US6, FR-018, FR-019; `quickstart.md` Cenário 8): o operador arrastou uma pasta do Finder com o projeto aberto; o cursor do macOS mostrou o selo verde de "+" e, ao soltar, nada aconteceu: sem diálogo de modo, sem fonte registrada. Causa lida no código: `lib.rs` trata o `DragDrop` em `on_webview_event`, mas para a janela principal o `tauri-runtime-wry` 2.12.5 entrega o evento como evento de janela (`WindowEvent::DragDrop`), então o tratador nunca é chamado. Corrigir tratando o `DragDrop` como evento de janela e repetir o Cenário 8 na janela (pasta, PDF e arquivo ignorado; soltar sem projeto aberto). PARCIAL (branch `fix/manual-session-defects`): `lib.rs` passou a tratar o `DragDrop` em `on_window_event` (`WindowEvent::DragDrop`), com a conversão do evento em sinal isolada em `drag_drop_signal`. Teste: `drag_and_drop_events_become_signals_and_only_drop_carries_paths`. ABERTO: repetir o Cenário 8 na janela real; 4.1.4 e 7.2.6 só fecham depois disso. CONFIRMADO na janela real em 2026-11-29, com a correção no `main` (`d18b854`): conferido pela API local: o projeto 2, criado às 12:40:30Z, recebeu a fonte 4 (`folder`, `in_place`, 12:40:45Z, 46 documentos) e a fonte 5 (`file`, `in_place`, 13:27:19Z, 1 documento, arquivo de outra pasta); total de 47 documentos (`GET /v1/projects/2/sources` e `GET /v1/projects/2/documents`). A API não distingue arrastar de escolher pelo diálogo: que as duas fontes vieram de arrasto é relato do operador. O resto do Cenário 8 (arquivo ignorado, soltar sem projeto aberto e destaque) também passou no mesmo dia e está na 7.2.6

Observações de usabilidade da mesma sessão (não são falhas de requisito; ficam para decisão do operador):

- Depois de uma cópia cancelada, os arquivos já copiados ficam na Pasta de dados sem registro, como manda o FR-047, mas a tela não mostra o caminho nem oferece limpeza.
- A segunda pasta adicionada ficou registrada como `in_place` e o operador acreditava ter escolhido a cópia. O diálogo de modo tem dois botões explícitos, com "Indicar no lugar" primeiro; a hipótese de foco ou Enter no primeiro botão não foi testada.
- Reteste de 2026-11-29: a primeira tentativa de soltar um PDF avulso não registrou nada (nenhuma fonte `file` na API às 12:41Z) e, segundo o operador, não mostrou mensagem nenhuma. O operador repetiu com um PDF de outra pasta e funcionou (fonte 5). Não foi confirmado se o primeiro PDF era um dos 46 da pasta já registrada no projeto nem se o diálogo de modo chegou a abrir; a causa não foi investigada. Se era um repetido, a spec prevê o aviso "já estava no projeto" (edge case "Mesmo PDF adicionado duas vezes ao mesmo projeto", FR-011). Dado posterior, da mesma data: às 14:04:26Z a API registrou a fonte 6 (`file`, `in_place`) para um PDF que já era documento da fonte 4 (a pasta); a fonte foi criada e nenhum documento novo entrou (47 no total). Ou seja, um PDF repetido que chega à API deixa uma fonte `file` registrada, o que não aconteceu na primeira tentativa. ESCLARECIDO pelo operador: a fonte 6 veio de um teste separado, em que ele soltou de propósito um PDF repetido. A tela mostrou a caixa "Resultado da operação" com o nome do arquivo, "0 novos" e "1 já estavam no projeto" (captura de tela do operador, de uma repetição do gesto), como prevê o edge case "Mesmo PDF adicionado duas vezes ao mesmo projeto" (FR-011): o requisito está cumprido. O operador tinha relatado antes que "não mostrou mensagem", porque a linha dentro da caixa não foi percebida como aviso. A primeira tentativa, a das 12:41Z, segue sem explicação: ali nenhuma fonte foi registrada.
- PDF repetido (mesma data): o resultado aparece só como a linha "1 já estavam no projeto" dentro da caixa de resultado, sem aviso próprio, e não foi percebido como mensagem pelo operador. Cada vez que o gesto é repetido, a API registra mais uma fonte `file` sem nenhum documento dela: a fonte 6 (2026-11-29T14:04:26Z) repete um PDF que já era documento da fonte 4 (a pasta) e a fonte 7 (2026-11-30T02:59:11Z) repete o PDF da fonte 5; o projeto 2 segue com 47 documentos (46 da fonte 4 e 1 da fonte 5). É o comportamento do contrato da API (`existing`), mas deixa fontes vazias repetidas na lista do projeto.

## Matriz de Dependencias

```mermaid
flowchart TD
    F1[Fase 1 - Requisitos e alinhamento de documentos]
    F2[Fase 2 - Fundacao do nucleo Rust]
    F3[Fase 3 - Cliente HTTP e comandos de projetos]
    F4[Fase 4 - Selecao, listagem, copia e registro]
    F5[Fase 5 - Arvore do projeto]
    F6[Fase 6 - Interface base]
    F7[Fase 7 - Interface projetos e Processar]
    F8[Fase 8 - Interface arvore e resultado]
    F9[Fase 9 - Seguranca, integracao e qualidade]
    F10[Fase 10 - Itens dependentes de decisao humana]

    F1 --> F2
    F2 --> F3
    F3 --> F4
    F3 --> F5
    F4 --> F6
    F5 --> F6
    F6 --> F7
    F6 --> F8
    F7 --> F9
    F8 --> F9
    F1 --> F10
    F7 --> F10
    F8 --> F10
```

Notas de ordem: dentro da FASE 2, as tarefas 2.1 e 2.2 (licença e `Channel`) são verificações de fundação e rodam primeiro; 2.1.4 e 2.2.4 podem bloquear as FASES 3 e 4. A FASE 10 é um ramo lateral: não bloqueia a FASE 9 nem o fechamento da feature, e cada uma de suas tarefas espera apenas a resposta do operador ao item citado no título.

## Resumo Quantitativo

| Fase | Tarefas | Subtarefas | Criticidade |
|------|---------|------------|-------------|
| 1 - Requisitos: alinhar documentos e fechar gaps | 6 | 30 | C (maior da fase) |
| 2 - Fundação do núcleo Rust | 4 | 25 | C |
| 3 - Cliente HTTP e comandos de projetos | 3 | 20 | C |
| 4 - Seleção, listagem, cópia e registro | 4 | 27 | C |
| 5 - Árvore do projeto | 1 | 7 | A |
| 6 - Interface: base | 3 | 15 | A |
| 7 - Interface: projetos e Processar | 3 | 20 | A |
| 8 - Interface: árvore e resultado | 2 | 14 | A |
| 9 - Segurança, integração e qualidade | 4 | 19 | C |
| 10 - Itens dependentes de decisão humana | 7 | 30 | C (10.6; as demais M) |
| **Total** | **37** | **207** | - |

## Escopo Coberto

| Item | Descricao | Fase |
|------|-----------|------|
| FR-001, FR-002 | Conexão só com a API em 127.0.0.1; sem escrita em originais; tela "Arquivos" inalterada | 3, 9 |
| FR-003 a FR-009, FR-020 | Projetos: API indisponível, criar, renomear, arquivar, desarquivar, sem exclusão | 3, 7 |
| FR-006 | Erros da API em português sem detalhe técnico | 2, 3, 6 |
| FR-010 a FR-012 | Diálogo nativo, listagem recursiva de PDFs, registro, escolha de modo | 4, 7 |
| FR-013 a FR-017 | Cópia confinada sem sobrescrita, falhas, progresso e responsividade | 4, 7 |
| FR-018, FR-019 | Arrastar e soltar | 4, 7 |
| FR-021, SC-011 | Porta e pasta de dados: configuração única da infraestrutura (dec-052, substitui block-001) | 2, 6, 11 |
| FR-022 a FR-026 | Árvore com status, ausência no disco, milhares de documentos | 5, 8 |
| FR-027 a FR-029 | Resultado no visualizador | 3, 8 |
| FR-030, FR-034, FR-035 | Ação mínima "Processar" | 3, 7 |
| FR-031, FR-032, FR-033 | Português, licenças, testes | 2, 6, 9 |
| FR-036 a FR-046 | Requisitos de estados, carregamento, responsividade, trava de adicionar, tema, teclado, limite de itens, `kind`/`mode` desconhecidos, parciais, não-UTF-8, atalhos simbólicos (escritos na spec na FASE 1; implementação e testes nas tarefas 4.x, 5.x, 7.x, 8.x) | 1, 4, 5, 7, 8 |
| Gaps de checklist | ux CHK002, CHK003, CHK009, CHK014, CHK016, CHK021, CHK023; api CHK002, CHK003, CHK008, CHK011, CHK012; security CHK012, CHK013, CHK014, CHK015 | 1 |
| Pendências do plan | (a) licenças do `reqwest`; (b) `Channel` com capability vazia | 2 |
| Itens `{humano}` | ux CHK013, CHK018, CHK022, CHK027; api CHK021; security CHK007, CHK020 (isolados, sem resposta) | 10 |

## Escopo Excluido

| Item | Descricao | Motivo |
|------|-----------|--------|
| Exclusão de projetos | A API tem a rota, o app não a oferece | FR-020: descrição do operador não pede e a rota remove arquivos de dados |
| Fluxo de eventos ao vivo, monitor de fila | Acompanhar jobs por SSE ou painel | L-4 e FR-035: pertence à `desktop-processing` |
| Escolha de motor, cancelar job, tentar de novo, reprocessar, histórico de jobs | Qualquer envio de `engine` diferente de `"auto"` | FR-035: pertence à `desktop-processing` |
| Imagens e arquivos de apoio do Markdown | Mostrar imagens referenciadas por caminho relativo | L-2: a API entrega só texto e zip de Markdown |
| Leitura própria de `stack/.env` | O app não tem leitor próprio do `.env`; reutiliza o da `desktop-stack-control` (`get_stack_settings`) | FR-021 (dec-052, substitui block-001/dec-009) |
| Mudanças na `project-api`, no CLI, na interface web e nos testes Python | Qualquer alteração em `src/artigo2md/` e `stack/` | Feature só consome contratos publicados |
| Outras plataformas além de macOS Apple Silicon | Windows, Linux, Intel | Briefing: app só para macOS |
| Respostas aos 7 itens `{humano}` | Decidir cancelar operação, persistência de estado, acessibilidade, acabamento, recuperação de pasta, aceite de risco e política de log | Decisão do dono do produto; ficam na FASE 10 até resposta |

## FASE 12 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 12.1 Status do job exibido em inglês depois de "Processar" num documento `[C]`

Ref: FR-034 / task 7.3 · tipo: `contradicts` · severidade: `CRITICAL`

FR-034 (`spec.md`, linha 293) manda apresentar em português o resultado de "Processar", inclusive, no documento, o status do job devolvido; FR-031 (linha 318) e o Princípio III de `docs/constitution.md` ("Mensagens ao Usuário em Português") pedem o texto visível em português. Em `desktop/src/components/ProjectDetail.svelte:240-242` o aviso é montado como `${messages.processDocumentJob}: ${outcome.jobStatus}`, com o valor cru de `Job.status` da API, e o teste `desktop/tests/project-detail.test.ts:410` fixa o texto "Status do job: pending". O rótulo em português já existe em `desktop/src/lib/project-status.ts:16-34` (`statusDisplay`) e é usado na árvore e no visualizador, mas não neste aviso. A severidade `CRITICAL` vem da regra de escalada por princípio MUST (Princípio III); o efeito observável é uma palavra em inglês dentro do aviso.

- [x] 12.1.1 Corrigir `desktop/src/components/ProjectDetail.svelte` conforme FR-034: mostrar o rótulo em português do status do job (por `statusDisplay`) e ajustar a asserção de `desktop/tests/project-detail.test.ts:410` — EVIDÊNCIA (2026-11-30): `ProjectDetail.svelte` monta o aviso com `statusDisplay(outcome.jobStatus).label`; `project-detail.test.ts` espera "Status do job: Na fila" e que "pending" não apareça na tela. `npm test`: 484 testes passam

<!-- converge-key: e4c797178ced -->

### 12.2 Limite de itens de `skipped` e `failed` é 5 no código e 20 em FR-042 `[A]`

Ref: FR-042 / task 7.3 · tipo: `contradicts` · severidade: `MEDIUM`

FR-042 (`spec.md`, linha 304) manda mostrar a contagem total e as 20 primeiras mensagens, seguidas de "e mais N", quando `skipped` ou `failed` têm mais de 20 itens; `plan.md` (linha 261) e a tarefa 3.3.2 repetem o limite de 20. O código usa `LIST_LIMIT = 5` em `desktop/src/components/ProjectDetail.svelte:44` (aplicado nas linhas 306-309 e 314-319) e o teste `desktop/tests/project-detail.test.ts:361-362` fixa o corte em 5 ("e mais 2" com 7 itens). A evidência da tarefa 7.3.3 registra "limite de 5 itens [PROPOSTA]", mas a spec continua com 20. O `plan.md` situa a regra no `OperationReport`; no código ela está em `ProjectDetail`.

- [x] 12.2.1 Corrigir `desktop/src/components/ProjectDetail.svelte` conforme FR-042 (limite de 20) e o teste correspondente; se o operador preferir manter 5, a mudança é na spec (skill `reconcile-docs`), não nesta tarefa — EVIDÊNCIA (2026-11-30): `LIST_LIMIT = 20` em `ProjectDetail.svelte`; `project-detail.test.ts` usa 22 itens em `skipped` e 21 em `failed` e confere as 20 primeiras mensagens de cada lista, a ausência da 21ª e "e mais 2" / "e mais 1". `npm test`: 484 testes passam

<!-- converge-key: f96dfb6512c7 -->

### 12.3 503 `data_dir_unavailable` ao abrir o Markdown sem a orientação de conferir "Configurações" `[A]`

Ref: FR-028 / task 8.2 · tipo: `partial` · severidade: `MEDIUM`

FR-028 (`spec.md`, linha 287) e o cenário US4-8 (linha 155) mandam apresentar o 503 `data_dir_unavailable` com a mensagem da API mais a orientação de conferir a pasta de dados em "Configurações". `describeError`, em `desktop/src/lib/api-errors.ts:51-68`, não tem caso para `data_dir_unavailable`: o código cai no `default` e devolve só a `message` da API. O `Viewer` mostra esse texto (`desktop/src/components/Viewer.svelte:86-89`) e o teste `desktop/tests/viewer-project.test.ts:136` espera só a mensagem. O 403 `path_not_allowed` da mesma regra está implementado (`api-errors.ts:54-55`); falta só o acréscimo do 503.

- [x] 12.3.1 Implementar em `desktop/src/lib/api-errors.ts`, conforme FR-028, o acréscimo da orientação de conferir a pasta de dados em "Configurações" para `data_dir_unavailable` no contexto `markdown` (texto em `desktop/src/lib/messages.ts`), com teste vitest — EVIDÊNCIA (2026-11-30): `describeError` ganhou o caso `data_dir_unavailable`, que no contexto `markdown` devolve a mensagem da API seguida de `messages.apiDataDirUnavailableHint` ("Confira a pasta de dados na configuração da infraestrutura, em Configurações."); fora desse contexto segue só a mensagem da API. Testes em `api-errors.test.ts` e `viewer-project.test.ts`. `npm test`: 484 testes passam

<!-- converge-key: 1034d6e74417 -->

### 12.4 Documento `rejected` numa fonte copiada não gera o aviso de cópia sem registro `[A]`

Ref: FR-016 / task 4.4 · tipo: `partial` · severidade: `MEDIUM`

FR-016 (`spec.md`, linha 270) manda informar que as cópias ficaram na pasta de dados sem registro quando a API recusa o registro, e o edge case "Pasta de dados configurada diferente da usada pela stack" (linha 227) inclui o documento `rejected` entre esses casos. Em `desktop/src-tauri/src/add_commands.rs`, `copied_unregistered` só é ligado no erro de um lote (linha 153) e no cancelamento (linhas 233 e 252); quando o lote é aceito com documentos em `rejected`, `absorb` (linhas 79-88) só preenche a lista e o ramo `Ok` (linhas 141-149) não liga a marca. Como `desktop/src/components/OperationReport.svelte:73` mostra o aviso só com `copiedUnregistered`, a cópia de um documento recusado fica na pasta de dados sem o aviso; a lista "recusados pela API", com a mensagem recebida, aparece (linhas 51-58 do mesmo componente).

- [x] 12.4.1 Implementar em `desktop/src-tauri/src/add_commands.rs`, conforme FR-016: no modo `copied`, ligar `copied_unregistered` quando a resposta traz documentos em `rejected`, com teste Rust — EVIDÊNCIA (2026-11-30): `register`, em `add_commands.rs`, liga `copied_unregistered` quando um lote aceito de fonte `copied` traz documentos em `rejected`; teste novo `rejected_documents_of_a_copied_source_are_reported_as_unregistered_copies` e asserção de que a fonte `in_place` com recusado não liga a marca. Na interface, `OperationReport.svelte` mostra, para a fonte registrada sem erro e com recusados, `messages.reportRejectedCopiesUnregistered` ("As cópias dos documentos recusados ficaram na pasta de dados sem registro; confira a pasta de dados em Configurações.") no lugar do texto geral, que diria que todas as cópias ficaram sem registro; coberto em `project-detail.test.ts`. `cargo test`: 540 passam e 1 falha, `stack::lifecycle::tests::up_exit_4_finds_the_busy_port_by_its_own_probe`, em arquivo que esta correção não toca: o teste sonda a porta 5672 real, ocupada pela stack em execução nesta máquina

<!-- converge-key: 1634ae1ee395 -->

## FASE 13 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 13.1 404 ao processar um documento fecha o projeto em vez de mostrar a mensagem recebida `[A]`

Ref: US7-5 / task 7.3 · tipo: `contradicts` · severidade: `MEDIUM`

O cenário US7-5 (`spec.md`, linha 217) diz que, numa resposta 404 ao processar um documento, o app mostra a mensagem em português recebida e que "em todos os casos a árvore é atualizada com o status real". Em `desktop/src/components/ProjectDetail.svelte`, `processDocument` (linhas 245-250) entrega o erro a `handleError` (linhas 96-104), que para todo `apiError` 404 `not_found` (`isProjectGone`, `desktop/src/lib/api-errors.ts:76-78`) chama `onGone` e devolve `null`: a tela volta à lista com o texto fixo "O projeto não existe mais." (`desktop/src/components/ProjectsView.svelte:142-145`), a mensagem recebida não aparece e `loadTree` não roda, porque o projeto já foi fechado (linha 250). O código segue o edge case "Projeto excluído por outro meio" (`spec.md`, linha 236) e a linha do 404 `not_found` de `contracts/project-api-usage.md` (linha 117); a única rota `DELETE` da API é a do projeto (`src/artigo2md/api/routes/projects.py:91`). Os casos 409, 422 e 503 do mesmo cenário conferem com o código. O teste `desktop/tests/project-detail.test.ts:417-420` cobre o 404 do pedido do projeto; não há teste de componente para o 404 de `enqueue_document`.

- [x] 13.1.1 Alinhar o 404 de `enqueue_document` entre `desktop/src/components/ProjectDetail.svelte` e US7-5: ou corrigir o código conforme US7-5 (mostrar a mensagem recebida e atualizar a árvore), com teste de componente, ou, se o comportamento atual (o do edge case da linha 236 de `spec.md`) é o desejado, a mudança é na spec (skill `reconcile-docs`), não nesta tarefa — EVIDÊNCIA (2026-11-30): resolvido na spec, sem mudança de código. O comportamento atual é o do edge case "Projeto excluído por outro meio" e do contrato (`contracts/project-api-usage.md`, linha do 404 `not_found`): a API só tem exclusão de projeto, então o 404 ao processar um documento significa que o projeto foi excluído. O cenário US7-5 passa a dizer isso e deixa de prometer a mensagem recebida e a atualização da árvore no 404 (`isProjectGone` em `desktop/src/lib/api-errors.ts:76`; uso em `desktop/src/components/ProjectDetail.svelte:98`). Não há teste de componente para o 404 de documento; o do projeto existe em `desktop/tests/project-detail.test.ts`

<!-- converge-key: b31220a0f572 -->

### 13.2 Citação `stack/.env.example:28` defasada em `plan.md` e `quickstart.md` `[A]`

Ref: plan.md Limites / quickstart.md Pré-requisitos · tipo: `contradicts` · severidade: `MEDIUM`

`plan.md` (linha 134, seção "Limites") e `quickstart.md` (linha 5, "Pré-requisitos") citam `stack/.env.example:28` como fonte do padrão `8778` de `ARTIGO2MD_API_PORT`. Conferido com `grep -n` em 2026-11-30: `stack/.env.example:28` é a linha de comentário "# painel não é publicado)." e `ARTIGO2MD_API_PORT=8778` está em `stack/.env.example:30`. A afirmação (padrão `8778`) confere com o arquivo; só o ponteiro de linha está errado. Mesma classe dos achados 14.1 e 15.3 de `docs/specs/desktop-stack-control/tasks.md`.

- [x] 13.2.1 Corrigir a citação de `stack/.env.example` nas duas passagens para a linha atual (conferindo com `grep -n` no momento da correção, não copiando o número desta tarefa); só documentação, sem alterar código — EVIDÊNCIA (2026-11-30): `plan.md` e `quickstart.md` citam `stack/.env.example:30`, onde está `ARTIGO2MD_API_PORT=8778` (conferido com `grep -n` nesta data)

<!-- converge-key: d78a0825fbc7 -->

### 13.3 Citação `desktop/README.md:12` defasada em `plan.md` `[A]`

Ref: plan.md Technical Context · tipo: `contradicts` · severidade: `MEDIUM`

`plan.md` (linha 34, "Target Platform") cita `desktop/README.md:12` como fonte de "arm64". Conferido com `grep -n` em 2026-11-30: `desktop/README.md:12` é uma linha do parágrafo "Rede" ("máquina, exceto os downloads de imagens Docker e de modelos…") e "somente Apple Silicon (arm64)" está em `desktop/README.md:20`. A afirmação confere com o arquivo; só o ponteiro de linha está errado.

- [x] 13.3.1 Corrigir a citação de `desktop/README.md` para a linha atual (conferindo com `grep -n` no momento da correção, não copiando o número desta tarefa); só documentação, sem alterar código — EVIDÊNCIA (2026-11-30): `plan.md` cita `desktop/README.md:20`, onde está "somente Apple Silicon (arm64)" (conferido com `grep -n` nesta data)

<!-- converge-key: 792577efa1db -->
