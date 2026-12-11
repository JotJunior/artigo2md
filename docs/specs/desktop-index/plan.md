# Implementation Plan: Índice do acervo no app desktop

**Feature**: `desktop-index` | **Date**: 2026-12-10 | **Spec**: [spec.md](./spec.md)

## Summary

Levar o índice do acervo para o app desktop sem tocar na CLI nem nos contratos de `document-index`. No núcleo Rust, um
gerente novo (`EmbedWorkerManager`) lança e para `artigo2md embed-worker` com o mesmo executor, as mesmas garantias de
sinal a grupo conferido, registro de órfão e máscara de credenciais do pool de conversão (research Decisions 1-4, 13);
uma etapa nova da primeira execução prepara os modelos com `embed-worker --download-models`, acompanha só as linhas
fixas do processo e guarda um registro do último download concluído, com o tamanho derivado do registro de integridade
do repositório por um programa Python fixo (Decisions 5-7). No detalhe do projeto, uma aba "Índice" consome as oito
rotas implementadas de `http-index.md` pelo `ApiClient` loopback existente, com consulta periódica de 2 s durante pedido
em curso, fluxo amostra → carga completa → nova tentativa, opção de indexação automática e o aviso "Indexar mesmo
assim" quando o worker do app não está em execução (Decisions 8-12).

## Technical Context

**Language/Version**: Rust (edição do crate `desktop/src-tauri`), TypeScript + Svelte 5 (`desktop/`), Python 3 só para o
programa fixo de leitura do registro e testes (`pyproject.toml`). Herdado; nada novo.
**Primary Dependencies**: Tauri 2, tauri-plugin-dialog, serde/serde_json, thiserror, reqwest (`=0.13.5`, json), libc,
security-framework (`desktop/src-tauri/Cargo.toml`); svelte, @tauri-apps/api (`desktop/package.json`). Nenhuma nova.
**Storage**: dois JSON em `app_data_dir` (`embed-worker.json`, `embedding-models.json`), no padrão de
`worker-pool.json`; o resto é da API (Postgres, fora do app).
**Testing**: `cargo test --locked` (testes inline com `FAKE_UV`, `ProcInspector` falso e `test_http.rs`), `npm test`
(vitest + jsdom, `tests/ui-helpers.ts`), `uv run pytest`; roundtrip opt-in com `ARTIGO2MD_STACK=1`.
**Target Platform**: macOS Apple Silicon (app Tauri), como `desktop-shell` (fonte: briefing, tabela de restrições
"Plataforma — App desktop só para macOS"; `CLAUDE.md` do projeto, "macOS, Apple Silicon").
**Project Type**: app desktop (núcleo Rust + webview) sobre API local em container.
**Performance Goals**: mudança de progresso na tela em até 5 s (FR-018/SC-003 `[PROPOSTA]`); parada do worker em até
60 s (SC-005 `[PROPOSTA]`).
**Constraints**: só `127.0.0.1`; credenciais só no ambiente do processo; nenhum percentual sem fonte; testes sem Docker,
sem broker e sem modelos; mensagens em português; sem alterar CLI/rotas (FR-034).
**Scale/Scope**: projetos com milhares de documentos (lista paginada 100/500); 1 worker de embeddings gerido.

## Constitution Check

*GATE: Deve passar antes do Phase 0. Re-checar apos Phase 1.*

| Principio | Status | Notas |
|-----------|--------|-------|
| I. Processamento Local, com Exceções Declaradas | PASS | O app só fala com `127.0.0.1` (`ApiClient`, `api_client.rs:103-111`); embeddings e índice rodam locais; o único acesso à rede é o `--download-models` confirmado pela pessoa (primeira execução, permitido pelo MUST "modelos só baixados na instalação, na primeira execução ou numa atualização pedida"); sem telemetria (`HF_HUB_DISABLE_TELEMETRY=1`). Nenhum documento sai da máquina. |
| II. Dependências com Licença Permissiva | PASS | Nenhuma dependência nova (research Decision 14). |
| III. Mensagens ao Usuário em Português | PASS | Todo texto novo no catálogo `messages.ts`; mensagens da API exibidas pela `message` em português; códigos de saída traduzidos no catálogo. |
| IV. Testes Antes do Commit | PASS | Testes Rust/vitest/pytest sem Docker; roundtrip e testes com modelos reais opt-in (`ARTIGO2MD_STACK=1`, `ARTIGO2MD_SLOW=1`) em projeto Compose isolado. |
| V. Veracidade de Dados — Zero Fabricação | PASS | Rotas, campos e códigos só de `http-index.md` e `api/routes/index.py`; linhas, códigos e caminhos do worker só de `cli.py`/`embedding/`; tamanho dos modelos lido do registro em tempo de execução; valores de desenho marcados `[PROPOSTA]`. Divergência spec↔código: troca de amostra na confirmação = 422, não 409 (research Decision 9) — corrigida em spec.md (FR-027, US5-6, tabela de contratos). |

## Project Structure

### Documentation (this feature)

```
docs/specs/desktop-index/
├── spec.md
├── plan.md              # este arquivo
├── research.md          # Phase 0
├── data-model.md        # Phase 1
├── quickstart.md        # Phase 1
└── contracts/
    ├── tauri-commands.md      # comandos Tauri novos
    ├── index-api-usage.md     # uso das rotas de document-index
    └── external-processes.md  # embed-worker, --download-models, programa de registro
```

### Source Code (repository root)

```
desktop/src-tauri/src/
├── lib.rs                     # registrar comandos novos; detectar worker de embeddings órfão no setup
├── commands.rs                # start/stop/resolve_previous_embed_worker, prepare_index_models
├── index_commands.rs          # NOVO: comandos do índice do projeto
├── index_types.rs             # NOVO: DTOs snake_case da API do índice
├── api_client.rs              # registrar submódulo index (rotas por id inteiro)
├── api_client/index.rs        # NOVO: 8 métodos, um por rota consumida
├── error.rs                   # ErrorCode::IndexModelsMissing
└── stack/
    ├── managed_process.rs     # NOVO: registro atômico, conferência de grupo/órfão extraídos de pool.rs
    ├── pool.rs                # passa a usar managed_process (sem mudança de comportamento)
    ├── embed_worker.rs        # NOVO: EmbedWorkerManager, translate_embed_exit, leitura de linhas
    ├── index_models.rs        # NOVO: leitura do registro, registro de download, etapa indexModels
    ├── embed_registry_probe.py# NOVO: programa fixo embutido (include_str!)
    ├── first_run.rs           # StepKind::IndexModels; DownloadFailure ampliado; campos da etapa
    ├── ops.rs                 # pré-condições, shutdown_for_close/close_work_pending com o worker novo
    └── mod.rs                 # InfraSnapshot.embedWorker; compute_summary inalterado (+ teste)
desktop/src-tauri/tests/
└── index_roundtrip.rs         # NOVO: roundtrip opt-in (ARTIGO2MD_STACK=1)
desktop/src/
├── lib/api.ts                 # funções novas (único invoke)
├── lib/types.ts               # tipos espelhados
├── lib/messages.ts            # textos pt (estados, motivos, etapa, aba Índice)
├── lib/index.svelte.ts        # NOVO: estado/consulta periódica da aba Índice
├── lib/index-errors.ts        # NOVO: describeIndexError
├── components/InfraPanel.svelte      # linha do worker de embeddings (visão geral + Workers)
├── components/FirstRunList.svelte    # etapa indexModels sem barra de progresso
├── components/ProcessingPanel.svelte # aba "Índice" em TABS
├── components/IndexPanel.svelte      # NOVO: status, ação principal, amostra, auto_index
├── components/IndexDocumentList.svelte # NOVO: lista paginada por estado, seleção p/ nova tentativa
└── components/IndexFullLoadDialog.svelte # NOVO: confirmação com resumo e estimativa
desktop/tests/                 # *.test.ts novos: index-panel, index-store, index-errors, infra-embed-worker
tests/
├── test_desktop_embed_registry_probe.py # NOVO: programa fixo × MODELS
└── test_index_desktop_roundtrip.py      # NOVO: opt-in, Compose isolado
```

**Structure Decision**: Estender os módulos existentes em vez de criar camadas: o worker novo vive em `stack/` ao lado
do pool, compartilhando um módulo extraído (`managed_process.rs`); a API do índice segue o padrão
`api_client/<área>.rs` + `<área>_commands.rs` + `<área>_types.rs` já usado por processamento; a interface ganha uma aba
no painel do projeto e uma linha no painel de infraestrutura. Nenhum arquivo em `src/artigo2md/` muda (FR-034).

## Mapa de requisitos → componentes

| Requisitos | Onde |
|------------|------|
| FR-001, FR-005, FR-009 | `InfraSnapshot.embedWorker`; `InfraPanel.svelte` (visão geral + Workers); `compute_summary` inalterado |
| FR-002, FR-003, FR-004, FR-007, FR-008 | `stack/embed_worker.rs`, `stack/managed_process.rs`, `ops.rs`, `commands.rs` |
| FR-006 | `ops.rs` `shutdown_for_close` / `close_work_pending` |
| FR-010 a FR-015 | `stack/index_models.rs`, `embed_registry_probe.py`, `first_run.rs`, `FirstRunList.svelte`, `NativeConfirmer` |
| FR-016 a FR-021 | `index_commands.rs`, `api_client/index.rs`, `index.svelte.ts`, `IndexPanel.svelte`, `IndexDocumentList.svelte` |
| FR-022 a FR-031 | `IndexPanel.svelte`, `IndexFullLoadDialog.svelte`, `ConfirmDialog.svelte`, `index-errors.ts` |
| FR-032, FR-036 | `ApiClient` loopback; `exec.rs` env/máscara; log só com código/status |
| FR-033, FR-035 | `messages.ts`; abas ARIA, `dialog-focus.ts`, estados com texto (não só cor); regiões ao vivo: `role="status"`/`aria-live="polite"` para estado e progresso (só em mudança de estado, marcos e conclusão), `role="alert"` para erros (research Decision 10) |
| FR-034, FR-037 | nenhum arquivo Python de produção alterado; testes com fakes; roundtrip opt-in |

## Convencoes de Borda

| Camada | Case style | Validacao | Fonte da verdade |
|--------|------------|-----------|------------------|
| API HTTP do índice (request/response) | snake_case | validação da própria API (`api/routes/index.py`); o app só desserializa | `docs/specs/document-index/contracts/http-index.md`, `src/artigo2md/api/routes/index.py` |
| DTO Rust da API (`index_types.rs`) | snake_case (campos iguais ao JSON; sem `deny_unknown_fields`) | serde `Deserialize`; `kind`/`state`/`reason` como `String` | `index_types.rs` conferido pelo roundtrip `index_roundtrip.rs` |
| IPC Rust → interface | camelCase | `#[serde(rename_all = "camelCase")]` no `Serialize` | `index_types.rs`, `stack/embed_worker.rs`, `first_run.rs` |
| Tipos TypeScript | camelCase | espelho manual + validação leve em `api.ts` | `desktop/src/lib/types.ts` (conferido por `desktop/tests/contract.test.ts`) |
| Arquivos em `app_data_dir` | camelCase + `schemaVersion` | `deny_unknown_fields`, dono/permissão conferidos | `data-model.md` (EmbedWorkerRecord, IndexModelsRecord) |
| Programa de registro → Rust | snake_case (JSON de uma linha) | serde com `deny_unknown_fields` | `contracts/external-processes.md` §3, `tests/test_desktop_embed_registry_probe.py` |
| Rotas (path) | `/v1/projects/{project_id}/index...` | só ids inteiros > 0 montados no Rust | `api_client.rs` `mod route` |
| Linhas do `embed-worker` | texto pt fixo | reconhecimento por trecho fixo | `contracts/external-processes.md` §1-2 |

**Mapper layer**: o próprio serde faz `snake_case` (API) → camelCase (IPC) nos DTOs Rust, como `api_types.rs`/
`processing_types.rs`; sem ORM. **Validação de shape**: só na borda API → Rust (desserialização + roundtrip); a interface
confia no IPC tipado e confere os exemplos reais em `contract.test.ts`.

## Riscos e mitigação

| Risco | Mitigação |
|-------|-----------|
| Regressão no pool ao extrair `managed_process.rs` | Extração mecânica; todos os testes de `pool.rs` continuam passando antes de qualquer uso pelo worker novo (tarefa própria). |
| `SIGTERM` durante o carregamento dos modelos deixa o filho `spawn` no grupo | `SIGKILL` ao grupo conferido após o prazo e `kill_leftovers` após saída inesperada (Decision 13). |
| Saída 1 ambígua | Regra por fase e mensagens fixas (Decision 4); testes por caso. |
| Mudança de atributos em `model_registry.py` | Teste Python do programa fixo quebra a suíte (Decision 5). |
| Valores de desenho (2 s, 30 s + 5 s, 30 s do programa) | Marcados `[PROPOSTA]`; SC-003/SC-005 medidos no quickstart. |

> Tarefas 9.4.1 e 9.4.2: 2 s (consulta) confirmado (mudança em 2000 ms no pior caso, meta de 5 s); 30 s + 5 s = 35 s (parada) confirmado dentro dos 60 s com fakes. Medição com modelos reais pendente no quickstart (cenário 3). Marcações `[PROPOSTA]` mantidas: origem preservada.

## Complexity Tracking

Sem violações de constitution a justificar.

## Re-check pós-design

| Principio | Status | Notas |
|-----------|--------|-------|
| I | PASS | Design não abre conexão nova fora de loopback; o programa de registro não acessa rede; download só com confirmação dupla (IPC + diálogo nativo). |
| II | PASS | Sem dependências novas. |
| III | PASS | Catálogo pt para estados, motivos, etapa e aba; nenhuma `reason` livre do worker exibida como mensagem principal (só nos detalhes). |
| IV | PASS | Todos os testes novos rodam sem Docker/broker/modelos; roundtrip opt-in isolado. |
| V | PASS | Nenhum campo/rota/valor sem fonte; formato do programa de registro é contrato novo marcado `[PROPOSTA]`. |
