# Verificação final do código: desktop-chat

**Feature**: `desktop-chat` | **Tarefas**: 8.6.1 e 8.6.2 | **Spec**: [spec.md](spec.md) | **Quickstart**: [quickstart.md](quickstart.md)

Registro do que foi executado e conferido na árvore atual (branch `desktop-chat`, antes da FASE 5). Resultado de cada linha vem de teste executado nesta verificação ou do commit citado; nada foi estimado. O que depende do visualizador de PDF (FASE 5), de provedor real, do WKWebView ou de pessoas fica registrado como pendente.

## Saídas dos testes na árvore atual

| Comando | Resultado |
|---------|-----------|
| `cargo test --locked` em `desktop/src-tauri` (com `~/.cargo/bin` no `PATH`) | biblioteca: 695 passaram, 0 falharam; demais alvos: todos `ok` (um teste `ignored` do alvo de 14) |
| `npm test` em `desktop/` | 46 arquivos, 897 testes, todos passaram |
| `uv run pytest` na raiz | 4076 passaram, 226 pulados (opt-in `ARTIGO2MD_STACK`, `ARTIGO2MD_DB_TESTS`, `ARTIGO2MD_SLOW`), 0 falharam |

## 8.6.1 Cenários do quickstart

| Cenário | Situação | Evidência |
|---------|----------|-----------|
| 1 Perguntar e ver a resposta chegando (FR-010, FR-011, SC-001, SC-002) | Automatizado, passou | `chat-stream.test.ts`, `chat-messages.test.ts` (pergunta vazia, 4000 e 4001, rascunho preservado, SC-001 e SC-002), `chat-metrics.test.ts`, `test_sse.rs` |
| 2 Segundo plano e barra de status (FR-002, FR-003) | Automatizado, passou; fechar o app em plena geração fica para a FASE 9 | `chat-shell.test.ts` (aba oculta e preservada, nada cancelado ao sair da aba, indicador em qualquer aba), `chat-stream.test.ts` (trocar de conversa não cancela). O reaparecer como `interrupted` depois de fechar o app depende do WKWebView e da API reais |
| 3 Citações e abrir o PDF (FR-023 a FR-029) | Parcial: citações e cartões passaram; "Abrir PDF" e o painel pendentes | Passou: `chat-citations.test.ts`, `chat-citation-cards.test.ts` (rótulos, marca de não verificada, nenhum "confirmado"/"fato", sem "Abrir PDF" para não encontrada). Pendente: painel de PDF, página `page_start`, erros de arquivo, SC-003 (FASE 5 e FASE 9) |
| 4 Conteúdo hostil e rede (FR-041, FR-042, SC-007) | Parcial: resposta, trecho e motivo hostis passaram; PDF com link e recurso remoto pendente | `chat-display-security.test.ts` (guarda de rede registra a tentativa, o teste não é vácuo), `plain-text.test.ts`, `security-config.test.ts`. Pendente: PDF com link remoto embutido (`chat-pdf.test.ts`, tarefa 5.4.5) |
| 5 Custo e provedor (FR-017 a FR-022, SC-005) | Automatizado, passou; Ollama real e Claude Haiku real ficam para a FASE 9 | `chat-cost.test.ts` (quatro estados de custo, "local, sem custo", sem teto nem estimativa), `chat-provider.test.ts`, `chat-availability.test.ts` |
| 6 Chave e aviso (US4, SC-008) | Automatizado, passou | `chat-key-notice.test.ts` (campo de senha, só o sufixo, varredura de DOM, log e IPC, aceite por versão, aviso novo pede novo aceite), `src-tauri` `assistant::keychain::tests` |
| 7 Propostas (US5, SC-010) | Automatizado, passou | `chat-proposals.test.ts` (clique repetido gera uma chamada, 409, `read_only` sem botões, `failure.message`, sem polling); roundtrip no cenário 9 |
| 8 Gerir conversas (US6, SC-006) | Automatizado, passou | `chat-conversations.test.ts` (filtro por projeto, confirmação, cancelar não apaga, 409 `conversation_busy`, projeto arquivado somente leitura, 404) |
| 9 Roundtrip contra a API real | Executado na tarefa 8.2 (commit 181a233, opt-in `ARTIGO2MD_STACK=1`, projeto Compose isolado); nesta verificação o teste foi pulado por ser opt-in e os exemplos reais seguem em `desktop/src-tauri/target/chat-roundtrip-samples.json` | `desktop/src-tauri/tests/chat_roundtrip.rs`, `tests/test_chat_desktop_roundtrip.py`, `contract.test.ts` |
| 10 Teclado, foco e leitor de tela (FR-046) | Automatizado, passou; conferência com leitor de tela real fica para a FASE 9 | `chat-a11y.test.ts` (ordem de foco, nome acessível, uma região `aria-live`, anúncio de início, rodada e fim sem `text_delta`, diálogo, contraste 4,5:1 e 3:1, `prefers-reduced-motion`) |
| 11 README e aviso (FR-047, SC-012) | Automatizado, passou; aprovação do texto é do operador (FR-048) | `tests/test_readme_notice.py`, `tests/test_llm_notice.py` |
| 12 Endurecimento (research, Decision 12) | Parcial | Passou: SSE com quadro sem fim, keep-alive mudo e quadro gigante (`sse.rs`, `test_sse.rs`), controles bidirecionais e rótulos imitando a interface (`plain-text.test.ts`, `chat-citation-cards.test.ts`), offsets inválidos e sobrepostos (`chat-citations.test.ts`), quinta geração simultânea (`the_fifth_generation_hits_the_local_cap_and_a_free_slot_reopens_it`). Pendente: PDF por link simbólico, FIFO e arquivo que cresce (tarefa 5.3.1), `MediaBox` gigante (tarefa 5.4) |

## 8.6.2 Rastreabilidade FR/SC contra os testes

Todas as linhas da tabela "Rastreabilidade FR/SC" do plan têm o teste citado existente e verde, exceto as que dependem da FASE 5.

| Requisitos | Situação |
|------------|----------|
| FR-001 a FR-032, FR-037 a FR-046, FR-044 | Com teste existente e verde (arquivos citados no plan; FR-044 em `messages.test.ts` e `contract.test.ts`) |
| FR-047, SC-012 | Com teste (`tests/test_readme_notice.py`); revisão linha a linha é do operador |
| FR-048, FR-049, SC-009 | Sem teste de comportamento por natureza: pendência humana (tarefas 9.1 e 9.2); o modelo do registro tem teste (`tests/test_usability_test_doc.py`) |
| SC-001, SC-002, SC-004, SC-005, SC-006, SC-007, SC-008, SC-010 | Com teste existente e verde |
| FR-033 a FR-036 | **Sem teste ainda**: `pdf_access.rs`, `pdf.ts`, `PdfPanel`, `chat-pdf.test.ts` não existem (FASE 5) |
| SC-003 | **Sem teste ainda**: lógica na FASE 5; tempo no WKWebView é conferência manual (tarefa 9.4) |
| SC-011 | **Sem teste ainda**: guarda de rede do PDF e conferência da licença do `pdfjs-dist` (tarefas 5.1 e 5.4.5); `pdfjs-dist` ainda não está em `desktop/package.json` |
| Contra provedores reais (Claude Haiku, Ollama) | Sem teste automatizado por desenho: conferência manual (tarefa 9.3) |

Conclusão: nenhum requisito fora da FASE 5 e da FASE 9 está sem teste.
