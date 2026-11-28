# Implementation Plan: Área de processamento no app desktop

**Feature**: `desktop-processing` | **Date**: 2026-11-28 | **Spec**: [spec.md](./spec.md)

## Summary

Aba "Processamento" no detalhe do projeto aberto (app desktop Tauri) com: monitor da fila do projeto alimentado
pelo SSE `GET /v1/projects/{project_id}/events` e reconciliado por `GET /v1/projects/{project_id}/documents`;
histórico por documento (eventos paginados, jobs, tentativas, nota e avisos); ações de cancelar, tentar de novo e
reprocessar com outro motor; e exportação do zip do projeto com gravação atômica. Só o núcleo Rust fala com a API,
pelo `ApiClient` herdado, estendido por um submódulo novo (`api_client/processing.rs`) que reusa base, políticas e
`execute`. O SSE é lido com `reqwest::Response::chunk()` e um parser próprio e chega ao webview por
`tauri::ipc::Channel` em lotes; reconexão e consulta periódica do estado do consumidor ficam no store do webview.
Nenhuma dependência nova. Decisões em [research.md](./research.md); modelos em [data-model.md](./data-model.md);
rotas da API consumidas (EXISTENTE) em [contracts/project-api-usage.md](./contracts/project-api-usage.md);
comandos IPC novos (PROPOSTA) em [contracts/commands.md](./contracts/commands.md).

## Technical Context

**Language/Version**: Rust 2021, `rust-version = "1.90"` (`desktop/src-tauri/Cargo.toml`); TypeScript 7.0.2 + Svelte 5.59.1 (`desktop/package.json`)
**Primary Dependencies**: `tauri =2.12.7`, `tauri-plugin-dialog =2.8.4`, `reqwest =0.13.5` (sem default features, `json`), `serde`, `serde_json`, `thiserror`; `@tauri-apps/api 2.12.5` — todas já existentes, nenhuma nova
**Storage**: N/A (estado em memória na sessão; o único arquivo gravado é o zip no destino escolhido pela pessoa)
**Testing**: `cargo test` (servidor simulado `test_http.rs` + novo `test_sse.rs`), `npm test` (vitest + jsdom); roundtrip com a stack atrás de `ARTIGO2MD_STACK=1`; gate da execução: `uv run pytest`
**Target Platform**: macOS 11+ (briefing §Restrições "Plataforma": app desktop só para macOS; versão mínima em `tauri.conf.json`, `minimumSystemVersion`), API em `127.0.0.1`
**Project Type**: app desktop (webview + núcleo Rust) cliente de API HTTP local
**Performance Goals**: evento → linha em ≤ 2 s com ≥ 5 jobs (SC-001); reconciliação ≤ 10 s após a API voltar (SC-002)
**Constraints**: só contratos existentes da project-api; webview sem conexão de rede (CSP `connect-src ipc: http://ipc.localhost`); capability vazia; mudanças pequenas e aditivas nos arquivos herdados (FR-003); log só com códigos (FR-030)
**Scale/Scope**: projetos com milhares de documentos, rajadas de eventos (fila de 1000 por assinante na API, `live.py:32`), histórico com milhares de eventos, zip até 512 MiB (`api/export.py:30`)

## Constitution Check

*GATE: Deve passar antes do Phase 0. Re-checar apos Phase 1.* Constitution 1.2.0.

| Principio | Status | Notas |
|-----------|--------|-------|
| I. Processamento 100% Local | PASS | Única conexão: `http://127.0.0.1:<porta>` pelo `ApiClient` (sem proxy, sem redirecionamento); webview sem rede; nada sai do computador (FR-001, FR-029; teste de loopback do Cenário 8) |
| II. Licenças permissivas | PASS | Nenhuma dependência nova; licenças das crates usadas verificadas na fonte do registro (research Decision 16) |
| III. Mensagens em português | PASS | Mensagens novas em `processing-messages.ts`; `message` da API exibida como recebida (português, `http-api.md`) |
| IV. Testes antes do commit | PASS | `cargo test` + `npm test` com API e SSE simulados obrigatórios; roundtrip real gated por `ARTIGO2MD_STACK=1` |
| V. Zero Fabricação | PASS | Toda rota/campo/evento cita a fonte em `contracts/project-api-usage.md` e `data-model.md` §1; valores de projeto marcados [PROPOSTA]; lacunas L-1..L-8 da spec respeitadas sem contrato suposto |

**Re-check pós-design**: PASS. O design não cria serviço, camada de persistência nem cliente HTTP paralelo; o
único acréscimo de mecanismo é o estado gerenciado `ProcessingState` (um fluxo e uma exportação por vez), exigido
pelos FR-009 e FR-028. Nenhum eixo estrutural (linguagem, stack, arquitetura, persistência, ambiente, tier) é
fixado por este plano: todos herdados da `desktop-shell`/`desktop-projects`.

## Arquitetura

```mermaid
flowchart LR
  subgraph Webview["Webview (Svelte)"]
    PD["ProjectDetail.svelte (aba nova)"] --> PP["ProcessingPanel.svelte"]
    PP --> QM["QueueMonitor.svelte"]
    PP --> DH["DocumentHistory.svelte"]
    PP --> EX["ExportButton.svelte"]
    QM & DH & EX --> ST["processing.svelte.ts"]
    ST --> API["api.ts (wrappers novos)"]
  end
  subgraph Core["Núcleo Rust"]
    API -- invoke / Channel --> PC["processing_commands.rs"]
    PC --> PS["ProcessingState (1 fluxo, 1 exportação)"]
    PC --> LS["live_stream.rs (parser SSE)"]
    PC --> ZE["zip_export.rs (temp + rename)"]
    PC --> AC["ApiClient + api_client/processing.rs"]
  end
  AC -- "HTTP 127.0.0.1:porta" --> PAPI["project-api"]
```

Fluxo do monitor: abrir a aba → `get_processing_snapshot` (A1) → `get_jobs` para as linhas exibidas (A3) →
`open_project_events` (A2) com `Channel`; lotes aplicados por quadro de animação; fim do fluxo → espera crescente →
reabre e refaz A1; `get_consumer_status` (A11) a cada 5 s [PROPOSTA]; sair da aba ou trocar de projeto →
`close_project_events`.

## Arquivos herdados tocados (FR-003)

Somente acréscimos; nenhuma renomeação, movimentação, reformatação ou reescrita.

| Arquivo herdado | Origem | Mudança | Tamanho esperado |
|-----------------|--------|---------|------------------|
| `desktop/src-tauri/src/api_client.rs` | desktop-projects | declarar o submódulo `mod processing;` (+ comentário de 1 linha) | +2 linhas |
| `desktop/src-tauri/src/lib.rs` | desktop-shell/projects | `pub mod` dos 5 módulos novos, `#[cfg(test)] mod test_sse;`, `app.manage(ProcessingState::default())`, 12 entradas em `generate_handler!` | +~20 linhas |
| `desktop/src/lib/api.ts` | desktop-shell/projects | 12 wrappers novos no fim + import dos tipos de `processing-types.ts` | +~70 linhas |
| `desktop/src/components/ProjectDetail.svelte` | desktop-projects | import de `ProcessingPanel`, estado da aba, barra de abas acessível por teclado, render condicional do painel e callback "Abrir Markdown" | +~25 linhas |

Reusados **sem mudança**: `api_types.rs` (`Job`, `ApiErrorEnvelope`), `error.rs` (`ErrorCode` sem códigos novos),
`project_config.rs` (`client_for`), `state.rs` (`AppState::logged`), `test_http.rs`, `limits.rs`,
`project-status.ts` (`statusDisplay`), `api-errors.ts` (`describeError`, `isProjectGone`), `messages.ts`,
`types.ts` (`AppError`), `projects.svelte.ts` (`projectsState.openProject`, `isWritable`), `ProjectTree.svelte`,
`Viewer.svelte`, `Cargo.toml`, `package.json`, `tauri.conf.json`, `capabilities/default.json`.

## Project Structure

### Documentation (this feature)

```text
docs/specs/desktop-processing/
├── spec.md
├── plan.md                       # This file
├── research.md                   # Phase 0
├── data-model.md                 # Phase 1
├── quickstart.md                 # Phase 1
└── contracts/
    ├── project-api-usage.md      # EXISTENTE (rotas consumidas)
    └── commands.md               # PROPOSTA (comandos IPC)
```

### Source Code (repository root)

```text
desktop/
├── src-tauri/src/
│   ├── api_client.rs                 # herdado: +mod processing;
│   ├── api_client/
│   │   └── processing.rs             # NOVO: impl ApiClient (A1..A11), mod route, cliente de streaming
│   ├── processing_types.rs           # NOVO: DTOs da API (data-model §1)
│   ├── processing_model.rs           # NOVO: modelos IPC camelCase (data-model §2)
│   ├── processing_commands.rs        # NOVO: 12 comandos + funções *_with testáveis + ProcessingState
│   ├── live_stream.rs                # NOVO: parser de quadros SSE, lotes, teto de quadro
│   ├── zip_export.rs                 # NOVO: gravação em temporário + sync + rename, limpeza
│   ├── test_sse.rs                   # NOVO (cfg(test)): servidor SSE simulado com quadros espaçados
│   └── lib.rs                        # herdado: registros
├── src/
│   ├── lib/
│   │   ├── api.ts                    # herdado: +wrappers
│   │   ├── processing-types.ts       # NOVO: tipos IPC + REQUESTED_ENGINES
│   │   ├── processing-messages.ts    # NOVO: textos pt-BR, rótulos de event_type
│   │   ├── processing-errors.ts      # NOVO: too_many_streams, export_in_progress → describeError
│   │   └── processing.svelte.ts      # NOVO: store (monitor, reconexão, guarda de final, status, histórico, exportação)
│   ├── components/
│   │   ├── ProjectDetail.svelte      # herdado: +aba
│   │   ├── ProcessingPanel.svelte    # NOVO
│   │   ├── QueueMonitor.svelte       # NOVO
│   │   ├── DocumentHistory.svelte    # NOVO
│   │   ├── JobAttempts.svelte        # NOVO
│   │   ├── EngineDialog.svelte       # NOVO
│   │   └── ExportButton.svelte       # NOVO
│   └── styles/
│       └── processing.css            # NOVO (importado por ProcessingPanel; CSP style-src 'self')
└── tests/
    ├── processing-store.test.ts      # NOVO
    ├── processing-components.test.ts # NOVO
    ├── processing-errors.test.ts     # NOVO
    └── processing-contract.test.ts   # NOVO (wrappers ↔ comandos registrados)
```

**Structure Decision**: tudo o que é da área de processamento vive em arquivos novos; os quatro arquivos herdados
recebem só registro/ligação (tabela acima). O `ApiClient` é estendido por submódulo para não editar o corpo do
arquivo herdado (research Decision 6).

## Convencoes de Borda

| Camada | Case style | Validacao | Fonte da verdade |
|--------|------------|-----------|------------------|
| API payload (request/response, SSE `data`) | snake_case | serde no Rust; campos desconhecidos ignorados | `contracts/project-api-usage.md` (EXISTENTE; código `src/artigo2md/api/`) |
| Rust DTO da API | snake_case (campos Rust = nomes da API) | `#[derive(Deserialize)]` sem `deny_unknown_fields` | `processing_types.rs` |
| Rust modelo IPC | camelCase | `#[serde(rename_all = "camelCase")]` | `processing_model.rs`, `contracts/commands.md` |
| Argumentos de comando Tauri | camelCase no `invoke` ↔ snake_case no Rust | conversão padrão do Tauri; ids `u64` > 0 | `contracts/commands.md` |
| TS tipos IPC | camelCase | tipos estáticos; teste de contrato dos wrappers | `processing-types.ts` |
| URL path/query da API | caminhos fixos, só ids inteiros e `limit`/`offset` inteiros | montados em `api_client/processing.rs::route` | `contracts/project-api-usage.md` |

**Mapper layer**: DTO da API → modelo IPC em `processing_model.rs` (`From`), que também descarta `path`,
`markdown_path`, `last_event_at` e ids internos não usados. Sem ORM. Sem Zod (não usado no projeto): a validação
de forma é o serde no Rust; o roundtrip real (quickstart, Cenário 9) confere o shape contra a API viva.

## Regras de comportamento (resumo; detalhe na research)

- **Um fluxo por vez** (FR-009): `ProcessingState` aborta o anterior; lotes levam `projectId` + `generation`.
- **Ao vivo é sinal; A1 é verdade** (FR-010): reconsulta ao abrir, ao reconectar, em "Atualizar" e após 409.
- **Final é final** (FR-013): job com status final não volta a ativo por evento tardio.
- **Sem percentual/ETA** (FR-007): só `message` e `attempt`.
- **Ações por status** (FR-012, FR-020..FR-024): Cancelar só `pending`/`running`; Tentar de novo só
  `failed`/`cancelled`; Reprocessar só `succeeded`/`failed`/`cancelled`; nenhuma ação que crie job em projeto
  arquivado; `not_processed` continua com o "Processar" herdado. Botões desabilitados durante o pedido.
- **Motores** (FR-025): exatamente os 5 de `REQUESTED_ENGINES`, sem afirmar instalação.
- **Exportação** (FR-026..FR-028): diálogo antes do pedido, temporário + rename, uma por vez, sem caminho no webview.
- **Texto puro** (FR-032): toda string da API por interpolação de texto do Svelte, nunca `{@html}`.
- **Acessibilidade** (FR-031, SC-009): `statusDisplay` (rótulo + marca), abas e ações por teclado com foco visível.
- **Log** (FR-030): `AppState::logged` (só código); nada de `message`, nome de documento ou caminho.

## Limites [PROPOSTA]

| Limite | Valor | Motivo |
|--------|-------|--------|
| `read_timeout` do SSE | 45 s | 3× keep-alive de 15 s (`live.py:33`) |
| `read_timeout` da exportação | 120 s | a API monta o zip antes de responder |
| Teto do zip recebido | `Content-Length` obrigatório, ≤ 528 MiB, e total gravado igual a ele | teto da API de 512 MiB de Markdown antes da compressão (`api/export.py:30`) + folga do zip; conferido no cliente (research Decision 13) |
| Teto de um quadro SSE | 1 MiB | memória limitada; acima → fim do fluxo com `frameTooLarge` e reconexão |
| Espera de reconexão | 1 s, 2 s, 4 s, 5 s… | SC-002 (≤ 10 s) |
| Consulta de `GET /v1/status` | 5 s | FR-011 |
| Ids por `get_jobs` / simultâneos | 50 / 4 | FR-033, L-1 |
| Página local do monitor | 50 linhas | FR-033 |
| Página do histórico | 100 (`limit` da API 1..500) | FR-014 |
| Finalizados nesta sessão | 200 mais recentes por projeto, contadores por status continuam; páginas locais de 50 | FR-033; ux CHK015 (research Decision 17) |

## Complexity Tracking

Sem violações de constitution; nada a justificar.
