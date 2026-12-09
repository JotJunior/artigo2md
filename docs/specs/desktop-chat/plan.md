# Implementation Plan: Aba "Assistente" no app desktop (desktop-chat)

**Branch**: `desktop-chat` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)
**Input**: spec com as Clarifications da sessão 2026-12-08 (título opcional, geração em segundo plano, texto simples, PDF em painel ao lado, status do job sem polling).

## Summary

Entregar a aba "Assistente" do app Tauri 2: lista e gestão de conversas, envio de pergunta com resposta ao vivo, cartões de citação que abrem o PDF original num painel ao lado, escolha de provedor, custo, propostas de ação, chave da Anthropic e aviso do Princípio I, README e protocolo do teste de usabilidade. **Abordagem técnica** (detalhe em [research.md](research.md)): o núcleo Rust ganha um módulo `chat` que fala com `/v1/conversations*` e `/v1/assistant/*` com o token do app, lê o SSE do `POST .../messages` e o repassa à interface por `tauri::ipc::Channel`, mantendo a geração viva enquanto a pessoa troca de conversa ou aba; a interface Svelte 5 guarda o estado num store de módulo e renderiza tudo como texto simples; o PDF é lido pelo núcleo (só `document_id` entra, o caminho nunca sai) e desenhado em canvas com `pdfjs-dist` 6.5.438 (Apache-2.0), sem camada de anotações e sem rede. Nenhum campo, rota ou valor de API foi criado: os contratos consumidos são os de `chat-http.md`, `assistant-http.md` e `http-api.md` ([contracts/tauri-commands.md](contracts/tauri-commands.md)).

## Technical Context

**Language/Version**: Rust (`rust-version = 1.90`, `desktop/src-tauri/Cargo.toml`) e TypeScript 7.0.2 com Svelte 5.59.1 (`desktop/package.json`); sem Python novo.
**Primary Dependencies**: `tauri =2.12.7`, `reqwest =0.13.5` (feature `json`; streaming por `chunk()`), `security-framework` (Keychain, já usado); front: `@tauri-apps/api 2.12.5`, `svelte`, `vite 8.3.8`, `vitest 5.1.1`. **Novas**: `pdfjs-dist 6.5.438` exata, **única** dependência nova (Apache-2.0; `optionalDependencies` Node-only MIT fora do bundle — licença e limite de verificação em research, Decision 1). Nenhuma crate nova prevista: o `ApiClient` é estendido (variante `POST` do cliente de streaming de `api_client/processing.rs` e rotas de chat em `api_client/chat.rs`).
**Storage**: N/A no app (conversas no Postgres da stack, via API); estado de interface só em memória.
**Testing**: `cargo test --locked` (unidade com `test_http.rs`/`test_sse.rs`; integração `tests/chat_roundtrip.rs` com `ARTIGO2MD_STACK=1`), `npm test` (`vitest` + `jsdom`, guarda de rede), `uv run pytest` antes de commit (`CLAUDE.md`, Constitution IV).
**Target Platform**: macOS Apple Silicon, WKWebView (`build.target = "safari14"` em `vite.config.ts`).
**Project Type**: app desktop (Tauri) sobre API local em container.
**Performance Goals**: SC-001 (primeiro texto <= 1 s após recebido) e SC-003 (PDF de até 50 páginas na página em <= 2 s), refinados em research, Decision 10.
**Constraints**: nada de documento sai da máquina; sem telemetria; token só no Rust; CSP de produção sem origem remota, `data:`, `unsafe-eval`; mensagens em português; sintaxe em inglês.
**Scale/Scope**: monousuário; uma conversa visível, várias gerando; mensagens paginadas por `limit`/`offset` (1..500).
**Unknowns**: nenhum estrutural. Quatro não verificados do pdf.js (WKWebView, cMaps/fontes sob CSP, `FontFace`, `isEvalSupported`) viram o **spike T-pdf** com decisão registrada antes de implementar o painel (research, Decision 1).

## Constitution Check

*GATE: passou antes do Phase 0; re-checado depois do Phase 1.* Fonte: `docs/constitution.md` 2.0.0.

| Princípio | Status | Notas |
|-----------|--------|-------|
| I. Processamento local, com exceções | PASS | Nenhum arquivo nem Markdown completo sai; a interface não faz requisição de rede (guarda de teste, SC-007/SC-011); o PDF é lido do disco pelo núcleo e desenhado localmente; o envio ao LLM é da API (Exceção A, chave + aviso aceito, custo mostrado); sem telemetria; `chat_send` só fala com a API em `127.0.0.1` |
| II. Licença permissiva | PASS CONDICIONAL (T-licença) | `pdfjs-dist` Apache-2.0, sem dependência obrigatória transitiva; 12 pacotes opcionais Node-only MIT fora do bundle; fonte oficial citada. **Pendente de fechamento**: conferir `LICENSE` e `package.json` do tarball instalado (a leitura do relatório não baixou o tarball) — a tarefa T-licença bloqueia o avanço se divergir |
| III. Português | PASS | Catálogo único `lib/messages.ts`; erros da API usam a `message` pt-BR; sintaxe em inglês |
| IV. Testes antes do commit | PASS | `uv run pytest`, `cargo test --locked` e `npm test` previstos; testes que exigem Docker só em `ARTIGO2MD_STACK=1` com projeto Compose isolado |
| V. Veracidade de dados | PASS | Zero campo/rota inventado; nomes de comandos Tauri marcados `[PROPOSTA]`; o que a API não expõe está em "Lacunas conhecidas" da spec; o caminho do PDF vem da API, nunca é suposto |

**Re-check pós-design**: o design não adicionou serviço, crate nem camada além do módulo `chat` e do painel de PDF; PASS mantido. Complexity Tracking vazio.

## Project Structure

### Documentation (this feature)

```text
docs/specs/desktop-chat/
├── spec.md
├── plan.md                  # este arquivo
├── research.md
├── data-model.md
├── quickstart.md
├── usability-test.md        # modelo do registro (FR-049) — entregue na implementação
└── contracts/
    └── tauri-commands.md
```

### Source Code (caminhos reais verificados no repositório; **novos** marcados)

```text
desktop/
├── package.json                       # + pdfjs-dist 6.5.438 (exata)
├── vite.config.ts                     # worker/ativos do pdf.js como arquivos (assetsInlineLimit: 0 já existe)
├── src/
│   ├── App.svelte                     # + view "assistant", onOpenProcessing, prop generating na StatusBar
│   ├── components/
│   │   ├── Sidebar.svelte             # + item "Assistente" em WORK
│   │   ├── StatusBar.svelte           # + indicador de geração (forma + texto + aria-label)
│   │   ├── SettingsView.svelte        # + seções de chave e aviso
│   │   ├── ProjectDetail.svelte       # panelOpen elevado ao store (ir ao processamento)
│   │   ├── AssistantView.svelte                 # NOVO — sempre montada, hidden fora da aba
│   │   ├── ConversationList.svelte              # NOVO
│   │   ├── ConversationCreate.svelte            # NOVO — escopo, título opcional
│   │   ├── MessageView.svelte                   # NOVO — texto simples + marcas de citação
│   │   ├── CitationCard.svelte                  # NOVO
│   │   ├── ProposalCard.svelte                  # NOVO
│   │   ├── Composer.svelte                      # NOVO — validação FR-009, rascunho
│   │   ├── ProviderBar.svelte                   # NOVO — provedor, modelo, custo
│   │   ├── PdfPanel.svelte                      # NOVO — pdfjs, página, zoom, estados
│   │   ├── AssistantSettings.svelte             # EXISTENTE (Ollama) — não alterado
│   │   ├── AssistantKeySettings.svelte          # NOVO — chave (assistant_key_*)
│   │   └── AssistantNotice.svelte               # NOVO — aviso e aceite por versão
│   ├── lib/
│   │   ├── chat.ts                              # NOVO — único módulo que invoca os comandos de chat
│   │   ├── chat.svelte.ts                       # NOVO — store (gerações, rascunhos, painel PDF)
│   │   ├── citations.ts                         # NOVO — corte por code points
│   │   ├── pdf.ts                               # NOVO — carga e render com pdfjs-dist
│   │   ├── messages.ts                          # + textos do chat (catálogo pt-BR)
│   │   ├── types.ts                             # + View "assistant", ERROR_CODES novos
│   │   └── icons.ts                             # + ícone do Assistente
│   └── styles/app.css                           # + estilos da aba
├── src-tauri/
│   ├── tauri.conf.json                # CSP só muda se o spike T-pdf provar necessidade
│   ├── src/
│   │   ├── lib.rs                     # registro dos comandos chat::commands::*
│   │   ├── error.rs                   # + ErrorCode novos e ALL
│   │   ├── live_stream.rs             # extrair divisão genérica de quadros SSE
│   │   ├── api_client/assistant.rs    # + PUT settings (provider)
│   │   ├── api_client/chat.rs                   # NOVO — rotas /v1/conversations* e /v1/documents/{id}
│   │   └── chat/                                # NOVO
│   │       ├── mod.rs, commands.rs, types.rs, state.rs (gerações por conversa), sse.rs, pdf_access.rs
│   └── tests/chat_roundtrip.rs                  # NOVO — opt-in ARTIGO2MD_STACK=1
└── tests/                             # NOVOS: chat-*.test.ts (store, citações, segurança de exibição, painel PDF, contrato)
README.md                              # + seção do assistente (FR-047)
docs/specs/desktop-chat/usability-test.md  # NOVO
```

**Structure Decision**: o módulo `chat` é novo e isolado para (a) não tocar a lista fechada de comandos do assistente nem a guarda de nomes (research, Decision 3), (b) manter o estado de geração por conversa separado do `ProcessingState`. O app continua com um único processo e um único cliente HTTP por comando (`ApiClient`).

## Convenções de Borda

Feature com 3 camadas: interface Svelte ↔ núcleo Rust ↔ API Python (a API já existe; o banco não é tocado).

| Camada | Case style | Validação | Fonte da verdade |
|--------|------------|-----------|------------------|
| API HTTP (request/response) | `snake_case`, datas ISO 8601, ids inteiros | validação do servidor (FastAPI/Pydantic) | `docs/specs/chat-engine/contracts/chat-http.md`, `assistant-http.md`, `http-api.md` e `src/artigo2md/api/routes/conversations.py` |
| Structs do núcleo Rust (desserialização da API) | `snake_case` (`serde`, sem `deny_unknown_fields`) | tolerante: ignora campo desconhecido (`chat-http.md`, abertura) | `desktop/src-tauri/src/chat/types.rs`, derivado do contrato |
| Ponte Tauri, **saídas** | `snake_case` | tipos TypeScript em `lib/chat.ts` | `contracts/tauri-commands.md` |
| Ponte Tauri, **argumentos** | `camelCase` (conversão padrão do Tauri) | `invoke` tipado | `contracts/tauri-commands.md` |
| Interface TypeScript (DTO do chat) | `snake_case` nos campos da API; `camelCase` em estado local | guarda de tipo em `chat.ts`; teste de contrato | `desktop/src/lib/chat.ts` |
| DB (Postgres `chat_*`) | N/A para esta feature | — | `chat-engine` (`src/artigo2md/store/migrations/`) |

**Mapper layer**: não há mapper entre `snake_case` e `camelCase` nos DTOs; só os **argumentos** de comando mudam de caixa, pela conversão do Tauri (mesmo comportamento já documentado em `desktop-assistant.md`). **Validação de contrato**: `cargo test` grava exemplos reais (do roundtrip, ver quickstart cenário 9) em `src-tauri/target/contract-samples.json` e `desktop/tests/contract.test.ts` os compara com os tipos do app; sem `ARTIGO2MD_STACK=1` as fixtures vêm dos exemplos do próprio contrato. Biblioteca de schema (Zod) **não** é introduzida: o repositório não a usa.

## Metas [PROPOSTA] da spec: resultado da validação

| Meta | Resultado | Como é verificada |
|------|-----------|-------------------|
| SC-001 (<= 1 s) | mantida | teste com SSE falso; acréscimo agrupado por quadro de animação (research, Decision 10) |
| SC-003 (<= 2 s, até 50 páginas) | mantida, **dependente de conferência manual** no WKWebView | lógica automatizada; tempo medido pelo operador (quickstart, cenário 3) |
| Zoom 0,5 a 3,0, passo 0,25 (data-model) | proposta do plan | ajustável na implementação sem mudar a spec |

## Ordem de entrega (insumo do `create-tasks`; alinhada às prioridades da spec)

1. **Fundação do núcleo**: módulo `chat` (tipos, `api_client/chat.rs`, estado de gerações, SSE genérico com regressão de `live_stream`), erros novos, lista fechada de comandos, teste da constante `DEFAULT_CHAT_TITLE`.
2. **Aba e conversa (US1, US6)**: view `assistant`, store, lista, criação (título opcional), envio com streaming, parar, apagar, status bar, preservação de estado.
3. **Citações e números (US2 sem PDF)**: marcas por code points, cartões, rótulos, avisos do servidor.
4. **Spike T-licença + T-pdf, depois visualizador (US7, US2)**: instalar `pdfjs-dist`, conferir licença do tarball, resolver os 4 não verificados, `document_pdf_probe/read`, `PdfPanel`, estados de erro.
5. **Provedor, custo, disponibilidade (US3)** e **chave + aviso (US4)**.
6. **Propostas (US5)** e navegação ao processamento.
7. **README (FR-047), `usability-test.md` (FR-049), roundtrip com stack isolada, regressão de segurança de exibição (SC-007) e de chave (SC-008).**

## Rastreabilidade FR/SC → componente e teste

| Requisitos | Componente (novo ou alterado) | Teste / verificação |
|------------|-------------------------------|---------------------|
| FR-001, FR-002, FR-003 | `Sidebar`, `AssistantView` (montada, `hidden`), `chat.svelte.ts`, `StatusBar` | `chat-shell.test.ts`; quickstart 2 e 10 |
| FR-004 a FR-008 | `ConversationList`, `ConversationCreate`, `conversation_*` | `chat-conversations.test.ts`; quickstart 8; teste da constante `DEFAULT_CHAT_TITLE` |
| FR-009 a FR-016, FR-045 | `Composer`, `MessageView`, `chat_send`/`chat_stop`, store | `chat-stream.test.ts` + `test_sse.rs`; quickstart 1 e 2 |
| FR-017 a FR-022, FR-040 | `ProviderBar`, `assistant_provider_set`, `assistant_availability_get` | `chat-cost.test.ts`; quickstart 5 |
| FR-023 a FR-029 | `citations.ts`, `CitationCard`, `MessageView` | `chat-citations.test.ts` (offsets, rótulos, texto exibido); quickstart 3 |
| FR-030 a FR-032 | `ProposalCard`, `proposal_*` | `chat-proposals.test.ts`; quickstart 7 |
| FR-033 a FR-036 | `PdfPanel`, `pdf.ts`, `document_pdf_*`, `pdf_access.rs` | `pdf_access` (unidade Rust) e `chat-pdf.test.ts`; spike T-pdf; T-licença; quickstart 3 e 4 |
| FR-037 a FR-039 | `AssistantKeySettings`, `AssistantNotice`, comandos de chave existentes | `chat-key-notice.test.ts`; quickstart 6 |
| FR-041 a FR-043 | helper único de texto, lint/teste contra `{@html}`, CSP | `chat-display-security.test.ts` com guarda de rede; `security-config.test.ts`; quickstart 4 |
| FR-044 | `messages.ts`, `ErrorCode`, `ERROR_CODES` | `messages.test.ts`, `contract.test.ts` |
| FR-046 | todos os componentes da aba | `chat-a11y.test.ts` (ordem de foco, rótulos, `aria-live` só no início, no fim e a cada rodada); quickstart 10 |
| FR-047, SC-012 | `README.md` | revisão linha a linha contra o aviso e a Constitution; quickstart 11 |
| FR-048, FR-049, SC-009 | `usability-test.md` | pendências humanas (operador) |
| SC-001, SC-002 | store + parser | `chat-stream.test.ts` |
| SC-003 | `PdfPanel` | automatizado só na lógica; tempo por conferência manual |
| SC-004, SC-007 | helper de texto, `MessageView`, `CitationCard` | `chat-display-security.test.ts` |
| SC-005 | `ProviderBar` | `chat-cost.test.ts` |
| SC-006 | `ConversationList`, `ConfirmDialog` | `chat-conversations.test.ts` + roundtrip |
| SC-008 | `AssistantKeySettings` | `chat-key-notice.test.ts` (varre DOM, log e IPC) |
| SC-010 | `ProposalCard` | `chat_roundtrip.rs` (stack isolada) + clique repetido na interface |
| SC-011 | `PdfPanel`, `package.json` | guarda de rede; T-licença |

## Endurecimento (gate `owasp-security`; sem achado critical/high)

Os achados F1 a F7 e os itens H1, H3 e H4 estão tratados em research, Decision 12, e viram requisitos de tarefa e de teste: helper único de exibição de texto, marca "referência" nas citações, leitura de PDF sem janela de TOCTOU e sem `path` em erro/log, `MAX_PDF_BYTES`, limites do SSE e do parser, teto local de gerações simultâneas, validação de offsets de citação, chave em `type=password`, `Mutex` no ler-e-regravar das configurações. O item de WebAssembly sob a CSP e os CVEs do pdf.js ficam abertos até o spike T-pdf e a T-licença (`npm audit`).

## Riscos e mitigação

- **pdf.js sob a CSP/WKWebView** (research, Decision 1): spike com decisão registrada; sem rede, sem afrouxar além de `'self'`.
- **Perda de geração ao recarregar a interface**: o núcleo mantém a leitura; a interface relê `messages` ao voltar.
- **Reabrir "sem título"**: depende da constante `DEFAULT_CHAT_TITLE`, protegida por teste.
- **Diferença de Node** (`engines` do `pdfjs-dist`): conferir o Node do CI em T-licença.

## Complexity Tracking

Sem violações de constitution; nada a justificar.
