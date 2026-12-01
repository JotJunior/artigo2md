# Implementation Plan: Gestão de projetos no app desktop

**Feature**: `desktop-projects` | **Date**: 2026-11-26 | **Spec**: [spec.md](spec.md)

## Summary

Nova área "Projetos" no app desktop (`desktop/`): CRUD mínimo de projetos (sem excluir), fontes no lugar ou copiadas
(diálogo nativo e arrastar e soltar), árvore do projeto com o status de cada PDF, abertura do Markdown vigente no
visualizador existente, a ação mínima "Processar" e o uso da pasta de dados e da porta da API vindas da configuração
da infraestrutura (`desktop-stack-control`; sem configuração própria, dec-052, 2026-11-27). Abordagem
(research.md): **todo HTTP sai do núcleo Rust** por um cliente `reqwest` restrito a `http://127.0.0.1:<porta>` (sem
proxy, sem redirecionamento); o webview mantém a CSP e a capability do `desktop-shell` sem nenhum acréscimo e
continua sem receber caminho absoluto de entrada — diálogos e arrastar e soltar viram **seleções por token** no Rust.
Listagem de PDFs, cópia confinada à `<pasta de dados>/sources/<projectId>/` e montagem da árvore também ficam no
Rust; a interface (Svelte 5) só apresenta. A project-api não muda; só seus contratos publicados são usados
(`contracts/project-api-usage.md`).

## Technical Context

**Language/Version**: Rust (edition 2021, `rust-version = "1.90"`) e TypeScript 7.0.2 + Svelte 5.59.1 (fonte:
`desktop/src-tauri/Cargo.toml`, `desktop/package.json`). Python sem mudança.
**Primary Dependencies**: existentes — `tauri =2.12.7`, `tauri-plugin-dialog =2.8.4`, `serde =1.0.229`,
`serde_json =1.0.154`, `thiserror =2.0.21`; `@tauri-apps/api 2.12.5`, `markdown-it 15.0.3`,
`@vscode/markdown-it-katex 1.1.2`, `katex 0.19.1`, `dompurify 3.5.0`. **Nova (cargo, direta)**:
`reqwest =0.13.5`, `default-features = false`, `features = ["json"]` (MIT OR Apache-2.0; grafo e licenças em
research.md, Decision 2). Nenhuma dependência npm nova.
**Storage**: nenhum banco no app; `settings.json` inalterado, `schemaVersion` 1, no diretório de configuração do app (`app_config_dir`, como no
`desktop-shell`; esta feature não acrescenta campo nem migração); a pasta de dados e a porta vêm de
`stack-settings.json` e do `stack/.env` da `desktop-stack-control` (lidos por `project_config.rs`); cópias em `<pasta de dados>/sources/<projectId>/`. Projetos, fontes, documentos e jobs são da API.
**Testing**: `cargo test` (unitários + servidor HTTP simulado em `127.0.0.1:0` só nos testes; roundtrip real atrás
de `ARTIGO2MD_STACK=1`), `npm test` (vitest + jsdom, `invoke` simulado), `uv run pytest` (gate do operador; Python
inalterado).
**Target Platform**: macOS 11.0+, Apple Silicon (fonte: briefing, "Plataforma" — app só para macOS; versão mínima em
`tauri.conf.json`, `bundle.macOS.minimumSystemVersion`; arm64 em `desktop/README.md:20`).
**Project Type**: app desktop (Tauri) cliente de API HTTP local.
**Performance Goals**: SC-002 (1 000 PDFs listados e registrados + árvore em ≤ 10 s), SC-003 (árvore de 5 000
documentos em ≤ 3 s após a resposta), SC-010 (resumo de "Processar" em ≤ 5 s após a resposta).
**Constraints**: rede só `127.0.0.1` (FR-001); sem escrita em originais (FR-002); cópia confinada (FR-014); texto em
pt-BR e sintaxe em inglês (FR-031); licenças do Princípio II (FR-032).
**Scale/Scope**: milhares de documentos por projeto; até 10 000 caminhos por pedido e lotes acima disso.

## Constitution Check

*GATE: antes do Phase 0 e re-checado após o Phase 1 (seção "Re-check").*

| Princípio | Status | Notas |
|-----------|--------|-------|
| I. Processamento 100% local | PASS | Única conexão: `127.0.0.1:<porta>` da API local (loopback, permitido pelo Princípio I). Webview sem `connect-src` novo; cliente Rust sem proxy e sem redirecionamento; nenhum documento sai da máquina |
| II. Licenças permissivas | PASS (com verificação final na implementação) | `reqwest` e transitivas lidas no registro local: MIT, Apache-2.0 ou dual (research Decision 2). O grafo exato do target macOS é conferido com `cargo tree` na implementação; licença fora do princípio → bloqueio humano |
| III. Português | PASS | Todo texto novo em `messages.ts`; mensagens da API já em português (`http-api.md`) |
| IV. Testes antes do commit | PASS | `cargo test`, `npm test`, `uv run pytest`; integração com a stack atrás de `ARTIGO2MD_STACK=1` |
| V. Veracidade de dados | PASS | Rotas, campos, códigos e limites da API só com fonte (`contracts/project-api-usage.md` [EXISTENTE]); interfaces novas marcadas [PROPOSTA] |

## Arquitetura

```text
webview (Svelte, CSP do desktop-shell, capability vazia)
  ProjectsView / ProjectDetail / ProjectTree / Viewer(projectResult)
        │ invoke (só desktop/src/lib/api.ts) + Channel (progresso, arrastar e soltar)
        ▼
núcleo Rust (desktop/src-tauri/src)
  project_commands.rs ── selection.rs (tokens) ── pdf_scan.rs ── copy.rs
        │                                  project_tree.rs
        ▼
  project_config.rs (load/client_for: pasta de dados e porta da configuração da infraestrutura,
        │            via stack::config::get_stack_settings)
        ▼
  api_client.rs (reqwest, http://127.0.0.1:<porta da infraestrutura>, sem proxy/redirect, limites)
        ▼
project-api (container, 127.0.0.1:${ARTIGO2MD_API_PORT} → 8000; stack/compose.yaml:81)
```

- **Fronteira de confiança** (emenda explícita ao `desktop-shell`, plan.md dele, "Fronteira de confiança"): o webview
  segue não confiável. Mantido sem exceção: **nenhum caminho absoluto, URL ou host vem da interface**; entradas são
  ids da API, `selectionId`, `mode` e `name`; a porta e a pasta de dados **não** são entrada da interface, vêm do núcleo
  Rust (`project_config.rs`). Saída: a interface recebe nomes e caminhos relativos; a **única exceção** de saída,
  só para exibição, é o texto `message` da API repassado sem alteração (pode citar caminhos do próprio usuário, ex.:
  `check_document_path` em `paths.py`), que nunca volta como entrada de comando. (A exceção anterior, o caminho da
  pasta de dados em "Configurações", `DataDirInfo.path`, **saiu** com a dec-052: a pasta é exibida e escolhida pela
  tela "Infraestrutura" da `desktop-stack-control`, não por esta feature.)
- **Rede (emenda ao FR-015 do `desktop-shell`)**: CSP e `devCsp` de `tauri.conf.json` **inalteradas**; navegação
  continua restrita por `is_allowed_navigation` (`lib.rs`); novas janelas continuam negadas. A conexão nova nasce
  só no Rust: `ApiClient::new(port: u16)` monta `http://127.0.0.1:{port}` (a porta vem de `project_config::client_for`)
  — o tipo não aceita host nem URL; pedidos
  só com caminhos montados por funções do módulo a partir de ids inteiros.
- **Disco (emenda ao confinamento do `desktop-shell`)**: leitura nova só sob seleções feitas pela pessoa (diálogo ou
  soltar), `try_exists` dos `path` de documentos devolvidos pela API (FR-025, só booleano) e a nova listagem do
  `refresh_source` sob o `path` de uma fonte `folder` + `in_place`; os dois últimos tratam o caminho da API como não
  confiável (tabela abaixo, linha "Caminho vindo da API"); escrita nova só sob
  `<dataDir canonizado>/sources/<projectId>/` (research Decision 6), com `dataDir` lido de `project_config::load`. Nenhum comando apaga,
  renomeia ou move original (FR-002); a única remoção é do próprio arquivo parcial `.…artigo2md-partial`.
- **Responsividade**: listagem, cópia e `try_exists` em `spawn_blocking`; HTTP `async`; árvore renderiza só pastas
  expandidas, em lotes por quadro; progresso por `Channel`.
- **Estado da interface**: `projects.svelte.ts` guarda projeto aberto + contador de geração; resposta de outro
  projeto ou geração antiga é descartada (FR-022); botões de escrita desabilitados enquanto o pedido corre (FR-034).

### Superfície de segurança para o gate owasp-security

| Ameaça | Controle |
|--------|----------|
| XSS no Markdown de resultado chama comandos | DOMPurify + `html: false` do `desktop-shell`; comandos não aceitam caminho/URL; seleções de uso único; nenhum comando de exclusão |
| XSS chama a API direto pelo webview | a API aceita a origem `tauri://localhost` (`http-api.md`, "Origem"), então a CSP sem `connect-src` novo é o controle que impede o `fetch` do webview; `security-config.test.ts` falha se a CSP ou a capability mudarem |
| Caminho vindo da API usado no disco (`try_exists`, listagem do `refresh_source`) | a resposta é dado não confiável (a porta pode apontar para outro serviço). Antes de tocar o disco, o Rust repete a regra de caminho da API (absoluto, sem componente vazio, `.` ou `..`; `paths.py`, `has_unsafe_component`); `try_exists` só para documento cujo `path` fica sob o `path` da fonte, por componentes (fora disso não confere o disco e não marca ausente); `refresh_source` só lista fonte `folder` + `in_place` que passe nessa regra, com as mesmas regras de `pdf_scan` (atalho só se o destino canônico estiver dentro da pasta, FR-046). Risco residual aceito: um serviço hostil na porta escolhida pode indicar uma pasta que exista no disco; o efeito se limita a nomes de PDF devolvidos a esse mesmo serviço de loopback |
| `message` da API na interface | exibida como texto (interpolação do Svelte, nunca `{@html}`); nunca volta como entrada de comando |
| SSRF / conexão a outro host | host fixo `127.0.0.1` no tipo; `Policy::none()`; `no_proxy()` e `default-features = false` (sem `system-proxy`); teste do 302 |
| Exaustão de memória por resposta grande | teto de bytes por resposta (`MAX_API_JSON_BYTES`, `MAX_MARKDOWN_BYTES`) lido em streaming; timeouts |
| Path traversal / atalho na cópia | componentes só de `read_dir`; `create_dir`/`create_new`/`hard_link` sem sobrescrita; canonização + conferência por componente da raiz e de cada pai (FR-014); teste com atalho plantado |
| Sobrescrita de dado do usuário | destino único por operação; `hard_link` falha em vez de substituir (FR-015) |
| Vazamento de detalhe técnico | `AppError.detail = null`; texto técnico só no log local; mensagens da API já sem senha/pilha (`http-api.md`) |
| Porta apontando para outro serviço de loopback | a porta é a `ARTIGO2MD_API_PORT` da configuração da infraestrutura (a validação 1 a 65535 é da `desktop-stack-control`); respostas que não são o JSON esperado viram `apiUnavailable`/genérico; nada é enviado além dos corpos documentados |
| TOCTOU entre canonizar e escrever | risco aceito, como no `desktop-shell`: a pasta de dados é do próprio usuário; mitigado por `create_new`/`hard_link` (nunca abre arquivo existente para escrita) |

### Aceite do risco residual (security CHK007)

Em 2026-11-27, por resposta ao bloqueio humano block-004 (decisão dec-047), o **operador** aceitou os dois riscos residuais da tabela acima, como estão escritos, sem mitigação adicional: (1) a linha "Caminho vindo da API usado no disco" — o risco residual descrito nela (serviço hostil na porta de loopback escolhida pela pessoa); (2) a linha "TOCTOU entre canonizar e escrever" (mitigado por `create_new`/`hard_link`). Quem aceitou: operador (sem nome de pessoa). Data: 2026-11-27. Referência: `checklists/security.md` CHK007.

### Log local e cancelamento (FR-048, FR-047)

- Log: só código, status HTTP, código de erro da API (validado por `[A-Za-z0-9_]{0,64}`) e contagens; nunca caminho de PDF nem `message` da API (`AppError::api_error` já deixa a `message` fora do `detail`). Retenção: a de `log.rs` (rotação a 1 000 000 de bytes para `artigo2md.log.1`, no máximo 2 arquivos, sem prazo por tempo).
- Cancelamento `[PROPOSTA]`: `cancel.rs` (`CancelToken`, sinal atômico) em `AppState`; `begin_operation` rearma o sinal; `cancel_operation` só o aciona se há operação em andamento. `pdf_scan.rs` confere o sinal a cada entrada, `copy.rs` a cada bloco lido e a cada arquivo; o registro na API (`register`) não é interrompido.

## Limites (constantes novas em `desktop/src-tauri/src/limits.rs`) [PROPOSTA]

| Constante | Valor | Motivo |
|-----------|-------|--------|
| `API_CONNECT_TIMEOUT_MS` | 2 000 | loopback; falha rápida para "API indisponível" |
| `API_REQUEST_TIMEOUT_MS` | 60 000 | lote de 10 000 caminhos numa transação |
| `MAX_API_JSON_BYTES` | 64 000 000 | teto de leitura de resposta JSON (listas de milhares de documentos) |
| `MAX_PATHS_PER_BATCH` | 10 000 | `MAX_PATHS_PER_REQUEST` da API (`paths.py:31`) |
| `MAX_BATCH_BODY_BYTES` | 16 777 216 | 16 MiB, limite de corpo da API (`http-api.md`, "Corpo") |
| `MAX_PENDING_SELECTIONS` | 16 | tokens guardados; o mais antigo sai |

`MAX_MARKDOWN_BYTES` e `LARGE_FILE_THRESHOLD_BYTES` são reaproveitados (`limits.rs`). A constante da porta padrão **não** é
desta feature: `DEFAULT_API_PORT` (8778; fonte: `src/artigo2md/infra.py:32`, `stack/.env.example:30`) é da
`desktop-stack-control` (`desktop/src-tauri/src/stack/env_file.rs`) e é só reutilizada por `project_config.rs`.

## Convenções de Borda

| Camada | Case style | Validação | Fonte da verdade |
|--------|------------|-----------|------------------|
| API payload (request/response) | `snake_case`, nomes em inglês | serde nos DTOs Rust, **sem** `deny_unknown_fields` (campos novos opcionais são compatíveis) | `docs/specs/project-api/contracts/http-api.md`; `contracts/project-api-usage.md` |
| DTOs Rust da API | campos `snake_case` iguais ao JSON (sem `rename_all`) | `serde::Deserialize` | `desktop/src-tauri/src/api_types.rs` (novo) |
| Valores enumerados da API (`status`, `kind`, `mode`) | texto cru (`not_processed`, `in_place`…) até a interface | mapeados só na apresentação; desconhecido → "Status desconhecido" | `http-api.md`, "Representações"; `desktop/src/lib/project-status.ts` (novo) |
| IPC Rust ↔ interface | `camelCase` (`serde(rename_all = "camelCase")`); comandos `snake_case` | serde no Rust; tipos espelho em TS + `contract.test.ts` com `contract-samples.json` | `desktop/src-tauri/src/model.rs` + `project_model.rs` (novo); `desktop/src/lib/types.ts` |
| `settings.json` | `camelCase`, `deny_unknown_fields`, `schemaVersion: 1` (inalterado por esta feature) | `AppSettings::is_valid`; sem migração | `desktop/src-tauri/src/model.rs`, `settings.rs` |
| Configuração da pasta de dados e da porta | `camelCase` (`StackSettings.dataDir`), `ports.api`; chaves `ARTIGO2MD_DATA_DIR` e `ARTIGO2MD_API_PORT` no `.env` | regras da `desktop-stack-control` (`stack/data_dir.rs::check`, `save_stack_settings`) | `desktop/src-tauri/src/stack/{config,stack_settings,data_dir,env_file}.rs`; `project_config.rs` |
| Rotas HTTP | caminhos fixos de `http-api.md`; ids inteiros no caminho; única querystring `include_archived` (bool) | montadas por funções de `api_client.rs` | `http-api.md` |

**Mapper layer**: `desktop/src-tauri/src/project_model.rs` converte DTOs da API (`api_types.rs`) nos modelos IPC,
retirando caminhos absolutos (relativiza para a árvore, nome de exibição para fontes). Sem ORM. Sem Zod: a
validação de entrada fica no Rust (serde + regras), como no `desktop-shell`.

## Project Structure

### Documentation (this feature)

```text
docs/specs/desktop-projects/
├── spec.md
├── plan.md                       # este arquivo
├── research.md                   # Phase 0
├── data-model.md                 # Phase 1
├── quickstart.md                 # Phase 1 (12 cenários, inclui roundtrip real)
└── contracts/
    ├── project-api-usage.md      # [EXISTENTE] o que da project-api é usado e como
    └── commands.md               # [PROPOSTA] comandos Tauri novos/alterados
```

### Source Code (repository root)

Árvore real de `desktop/` (lida nesta etapa); `+` = novo, `~` = alterado.

```text
desktop/
├── package.json                  # sem dependência nova
├── src-tauri/
│   ├── Cargo.toml                ~ + reqwest =0.13.5 (default-features = false, ["json"])
│   ├── Cargo.lock                ~ (regenerado: só o grafo do reqwest passa a ser usado no macOS)
│   ├── tauri.conf.json           (CSP e janela inalteradas)
│   ├── capabilities/default.json (inalterado: "permissions": [] — Channel validado com ela na tarefa 2.2, research D4)
│   ├── src/
│   │   ├── lib.rs                ~ módulos novos, comandos no generate_handler!, on_window_event (DragDrop)
│   │   ├── project_config.rs     + load(&StackContext) -> ProjectConfig{data_dir, api_port} e client_for;
│   │   │                           reutiliza stack::config::get_stack_settings (dec-052)
│   │   ├── commands.rs           (inalterado por esta feature: sem pick_data_dir próprio; fica o da stack-control)
│   │   ├── model.rs              (inalterado: AppSettings/UserSettings v1; sem apiPort, dataDir, DataDirInfo)
│   │   ├── settings.rs           (inalterado: reset volta aos padrões do desktop-shell)
│   │   ├── error.rs              ~ códigos novos + campo `api`
│   │   ├── state.rs              ~ selections, operation flag, drop channel
│   │   ├── limits.rs             ~ constantes novas
│   │   ├── paths.rs              (reaproveitado: canonical_root, has_extension)
│   │   ├── fs_tree.rs            (reaproveitado: critério de ordenação)
│   │   ├── api_client.rs         + cliente HTTP loopback, limites, mapeamento de erro
│   │   ├── api_types.rs          + DTOs da project-api (snake_case)
│   │   ├── project_model.rs      + modelos IPC e conversão
│   │   ├── project_commands.rs   + comandos de projetos, fontes, árvore, Markdown, Processar
│   │   ├── selection.rs          + seleções por token (diálogo e soltar)
│   │   ├── pdf_scan.rs           + listagem recursiva de PDFs
│   │   ├── copy.rs               + cópia confinada sem sobrescrita
│   │   └── project_tree.rs       + montagem da árvore e try_exists
│   └── tests/
│       └── api_roundtrip.rs      + roundtrip real (ARTIGO2MD_STACK=1)
├── src/
│   ├── App.svelte                ~ view "projects"
│   ├── components/
│   │   ├── Sidebar.svelte        ~ item "Projetos" depois de "Infraestrutura" (ordem: Arquivos, Infraestrutura, Projetos, Configurações)
│   │   ├── Viewer.svelte         ~ fonte de documento: folder | projectResult
│   │   ├── ProjectsView.svelte   + lista, criar, renomear, arquivar, mostrar arquivados, API indisponível
│   │   ├── ProjectDetail.svelte  + ações, área de soltar, árvore + visualizador, Processar e o resumo de Processar
│   │   ├── ProjectTree.svelte    + raízes por fonte
│   │   ├── ProjectTreeNode.svelte + nó (pasta/PDF, status, ausente no disco)
│   │   ├── ModeDialog.svelte     + "Indicar no lugar" / "Copiar para o projeto"
│   │   ├── ConfirmDialog.svelte  + confirmação de arquivar
│   │   └── OperationReport.svelte + resumo de registro/cópia
│   └── lib/
│       ├── api.ts                ~ wrappers dos comandos novos (único ponto de invoke)
│       ├── types.ts              ~ tipos espelho novos, ErrorCode, View
│       ├── messages.ts           ~ textos em pt-BR
│       ├── project-status.ts     + status → rótulo/marca
│       ├── api-errors.ts         + AppError (apiError) → mensagem
│       └── projects.svelte.ts    + estado do projeto aberto + geração
└── tests/
    ├── contract.test.ts          ~ amostras novas
    ├── security-config.test.ts   ~ + capability continua vazia
    ├── project-status.test.ts    +
    ├── api-errors.test.ts        +
    ├── projects-view.test.ts     +
    ├── project-detail.test.ts    +
    └── project-tree.test.ts      +
```

Sem mudança: `src/artigo2md/` (API, CLI, worker), `stack/`, `tests/` Python.

**Structure Decision**: comandos novos em `project_commands.rs` (o `commands.rs` do `desktop-shell` fica só com os
dele + configurações), lógica testável em módulos puros (`pdf_scan`, `copy`, `project_tree`, `api_client`),
mesma divisão "comando fino + função pura" de `commands.rs`.

## Mapa FR → componente

| FR | Onde |
|----|------|
| FR-001 | `api_client.rs` (host fixo, sem proxy/redirect); CSP inalterada (`security-config.test.ts`) |
| FR-002 | nenhum comando de escrita em original; tela "Arquivos" inalterada |
| FR-003 | `check_api` + `ProjectsView` ("Tentar de novo") |
| FR-004, FR-005, FR-007, FR-008, FR-009, FR-020 | `project_commands.rs` (projetos) + `ProjectsView`, `ConfirmDialog` |
| FR-006 | `error.rs` (`apiError`/`apiUnavailable`), `api-errors.ts`, `messages.ts` |
| FR-010 | `pdf_scan.rs`, `selection.rs`, `pick_source` |
| FR-011 | `add_selection`/`refresh_source` (lotes), `OperationReport` |
| FR-012 | `ModeDialog` (sem padrão pré-selecionado) |
| FR-013 a FR-016 | `copy.rs` + `add_selection` |
| FR-017 | `Channel<OperationProgress>`, `spawn_blocking` |
| FR-018, FR-019 | `on_window_event` com `WindowEvent::DragDrop` (`lib.rs`; era `on_webview_event` até a correção da tarefa 11.6.1), `watch_drag_drop`, `ProjectDetail` [reconciled:updated 2026-11-30 evidence=desktop/src-tauri/src/lib.rs:115] |
| FR-021 | `project_config.rs` (`load`, `client_for`; reutiliza `stack::config::get_stack_settings`), `copy.rs` (`dataDirUnavailable` para pasta inexistente, que não é diretório ou de caminho vazio; dec-057); escolha e validação da pasta e da porta são da `desktop-stack-control` |
| FR-022 a FR-026 | `project_tree.rs`, `get_project_tree`, `ProjectTree*`, `project-status.ts`, `projects.svelte.ts` |
| FR-027 a FR-029 | `read_project_markdown`, `Viewer` (`projectResult`) |
| FR-030, FR-034, FR-035 | `enqueue_project`, `enqueue_document`, `ProjectDetail` (ação e resumo de "Processar") [reconciled:updated 2026-11-30 evidence=desktop/src/components/ProjectDetail.svelte:299] |
| FR-036, FR-037 | `ProjectDetail` (estado vazio), `ProjectsView`, `ProjectTree*`, `Viewer` (indicadores de carregamento) |
| FR-038 | testes de responsividade (limite de 200 ms `[PROPOSTA]`), `Channel<OperationProgress>`, `spawn_blocking` |
| FR-039 | flag de operação no `AppState` (`operationInProgress`), `ProjectDetail` (ações desabilitadas) |
| FR-040, FR-041 | estilos do `desktop-shell` herdados; `ModeDialog`, `ConfirmDialog`, `ProjectTree*`, ações "Processar" (teclado e foco) |
| FR-042 | `ProjectDetail` (`LIST_LIMIT = 20`, limite de 20 itens, `[PROPOSTA]`; o resumo de "Processar" é montado em `ProjectDetail`, não em `OperationReport`) [reconciled:updated 2026-11-30 evidence=desktop/src/components/ProjectDetail.svelte:45] |
| FR-043 | `project_tree.rs`/`ProjectTree*` (rótulo genérico para `kind`/`mode` desconhecidos) |
| FR-044 | `copy.rs` (limpeza de `.<nome>.artigo2md-partial` antigos ao iniciar cópia) |
| FR-047 | `cancel.rs`, `state.rs` (`cancel_operation`), `pdf_scan.rs`, `copy.rs`, `add_commands.rs`, `ProjectDetail` (botão "Cancelar operação" na faixa de operação), `OperationReport` (aviso "Operação cancelada") [reconciled:updated 2026-11-30 evidence=desktop/src/lib/messages.ts:156] |
| FR-048 | `log.rs` (retenção existente), `error.rs` (`api_error`), teste em `add_commands.rs` |
| FR-049 a FR-052 | decisões do operador sem código novo (`projects.svelte.ts` já mantém o estado só em memória) |
| FR-045 | `pdf_scan.rs` (nomes não UTF-8 ignorados e contados em `nonUtf8Skipped`) |
| FR-046 | `pdf_scan.rs` (atalhos: destino canônico dentro da pasta, por componentes; contagem em `symlinksIgnored`; um registro por PDF canônico) e `selection.rs`/`add_selection` (arquivo avulso resolvido ao caminho canônico) |
| FR-031 | `messages.ts`; nomes em inglês |
| FR-032 | research Decision 2 + `cargo tree` na implementação |
| FR-033 | seção "Testes" |

## Testes (FR-033)

- **Rust (`cargo test`)**: `pdf_scan` (ocultos, maiúsculas, atalhos dentro/fora (decisão pelo caminho canônico, por componentes; `/a/pasta2` x `/a/pasta`), atalho quebrado, ciclo, PDF alcançado por dois caminhos (registrado uma vez), arquivo avulso que é atalho, sem permissão, não-UTF-8,
  vazia); `copy` (bytes idênticos, original intacto, colisão de pasta e de arquivo, parcial removido em falha,
  atalho plantado na raiz da cópia, pasta de dados ausente); `project_tree` (relativização, ordenação, fonte `file`,
  documento fora da fonte, `missingOnDisk`); `api_client` contra servidor simulado (cada rota usada, corpos exatos —
  inclusive `{"engine":"auto","not_processed":true}` e POST sem corpo —, lotes de 10 000/16 MiB, erros 400/403/404/
  409/413/422/503/500, corpo não-JSON, conexão recusada, 302 não seguido, resposta acima do teto); `project_config` (SC-011, testes em `project_config.rs`: sem `.env` valem
  `~/artigo2md-dados` e 8778; com `.env` valem seus valores e o espelho `dataDir` é atualizado; porta inválida no `.env`
  devolve `invalidParams` com o nome da variável); amostras de contrato em `contract-samples.json`.
- **Interface (`npm test`)**: mapeamento dos seis status + desconhecido (SC-007); mensagens de erro por código
  (SC-005); `ProjectsView` (vazio, criar, nome em branco, 409, arquivar com aviso, filtro); `ProjectDetail`
  (Processar habilitado/desabilitado, contagens, botão travado durante o pedido, ausência de controles de fila/motor,
  arquivado sem ações); árvore (expandir sem pedido, descarte por troca de projeto, 5 000 nós); `Viewer` modo
  `projectResult` (imagem relativa com aviso, links inativos, sem pedido quando `hasResult = false`); CSP e capability inalteradas.
- **Integração (`ARTIGO2MD_STACK=1`)**: `tests/api_roundtrip.rs` (quickstart, Cenário 12).
- **Gate**: `uv run pytest` (operador), `cargo test` e `npm test` antes de qualquer commit (Princípio IV).

## Re-check da Constitution (pós-Phase 1)

| Princípio | Status | Conferência |
|-----------|--------|-------------|
| I | PASS | Design não acrescenta destino de rede nem `connect-src`; o único cliente é loopback por construção |
| II | PASS (pendente `cargo tree` na implementação) | Uma dependência direta nova, permissiva; nenhuma npm |
| III | PASS | Textos novos centralizados em `messages.ts` |
| IV | PASS | Testes listados por FR; integração atrás de variável |
| V | PASS | `contracts/project-api-usage.md` só [EXISTENTE] com fonte; `commands.md`, data-model seções 2 e 3 e limites marcados [PROPOSTA] |

Complexidade: nenhum serviço, processo ou camada nova além de módulos do app existente; a seleção por token e o
cliente no Rust existem para manter a fronteira de confiança do `desktop-shell`, não por preferência.

## Complexity Tracking

Sem violação de constitution a justificar.

## Artefatos

| Arquivo | Status |
|---------|--------|
| docs/specs/desktop-projects/plan.md | Criado |
| docs/specs/desktop-projects/research.md | Criado |
| docs/specs/desktop-projects/data-model.md | Criado |
| docs/specs/desktop-projects/contracts/project-api-usage.md | Criado |
| docs/specs/desktop-projects/contracts/commands.md | Criado |
| docs/specs/desktop-projects/quickstart.md | Criado |

## Licenças verificadas na implementação (tarefa 2.1, 2026-11-26)

Comandos (em `desktop/src-tauri`, `cargo` 1.100.0): `cargo metadata --format-version 1 --filter-platform
aarch64-apple-darwin --locked` antes e depois de acrescentar `reqwest =0.13.5` (`default-features = false`,
`features = ["json"]`) ao `Cargo.toml`; `cargo tree --target aarch64-apple-darwin -p reqwest`. O `Cargo.lock` mudou
em 1 linha (`reqwest` entre as dependências do app: o crate já estava no lockfile como dependência do Tauri para
outros alvos). Grafo macOS arm64: **247 → 273 pacotes (+26)**; nenhum removido. Features resolvidas do `reqwest`:
`json`, `stream`. Licenças (campo `license` do `cargo metadata`) dos 26 pacotes novos:

- `MIT OR Apache-2.0` / `Apache-2.0 OR MIT`: `reqwest` 0.13.5, `atomic-waker` 1.1.2, `futures-channel`,
  `futures-core`, `futures-io`, `futures-macro`, `futures-sink`, `futures-task`, `futures-util` (todos 0.3.34),
  `httparse` 1.10.1, `ipnet` 2.12.2.
- `MIT`: `http-body` 1.1.0, `http-body-util` 0.1.5, `hyper` 1.13.0, `hyper-util` 0.1.21, `slab` 0.4.12,
  `tokio-util` 0.7.20, `tower` 0.5.3, `tower-http` 0.6.11, `tower-layer` 0.3.3, `tower-service` 0.3.3,
  `tracing` 0.1.44, `tracing-core` 0.1.36, `try-lock` 0.2.5, `want` 0.3.2.
- `Apache-2.0`: `sync_wrapper` 1.0.2.

Resultado: todos MIT e/ou Apache-2.0, dentro do Princípio II (versão 1.2.0); nenhuma licença copyleft nem MPL entre
os pacotes novos (as 5 crates MPL-2.0 do grafo já constavam no registro do `desktop-shell`). O único pacote sem
campo `license` no grafo é o próprio app (`publish = false`).
