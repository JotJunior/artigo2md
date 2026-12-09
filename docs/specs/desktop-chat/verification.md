# Verificação final do código: desktop-chat

**Feature**: `desktop-chat` | **Tarefas**: 8.6.1 e 8.6.2 | **Spec**: [spec.md](spec.md) | **Quickstart**: [quickstart.md](quickstart.md)

Registro do que foi executado e conferido na árvore final do código (branch `desktop-chat`, depois da FASE 5 e das correções da FASE 10, tarefas 10.1 a 10.13). Resultado de cada linha vem de teste executado nesta verificação ou do commit citado; nada foi estimado. O que depende de provedor real, do WKWebView com PDF real do acervo ou de pessoas (FASE 9) fica registrado como pendente.

## Saídas dos testes na árvore atual

| Comando | Resultado |
|---------|-----------|
| `cargo test --locked` em `desktop/src-tauri` (com `~/.cargo/bin` no `PATH`) | biblioteca: 709 passaram, 0 falharam; demais alvos (`api_roundtrip`, `chat_roundtrip`, `e2e_flow`, `processing_roundtrip`): todos `ok` (um teste `ignored` do alvo `e2e_flow`) |
| `npm test` em `desktop/` | 48 arquivos, 939 testes, todos passaram |
| `uv run pytest` na raiz | 4077 passaram, 226 pulados (opt-in `ARTIGO2MD_STACK`, `ARTIGO2MD_DB_TESTS`, `ARTIGO2MD_SLOW`), 0 falharam |

## 8.6.1 Cenários do quickstart

| Cenário | Situação | Evidência |
|---------|----------|-----------|
| 1 Perguntar e ver a resposta chegando (FR-010, FR-011, SC-001, SC-002) | Automatizado, passou | `chat-stream.test.ts`, `chat-messages.test.ts` (pergunta vazia, 4000 e 4001, rascunho preservado, SC-001 e SC-002), `chat-metrics.test.ts`, `test_sse.rs` |
| 2 Segundo plano e barra de status (FR-002, FR-003) | Automatizado, passou; fechar o app em plena geração fica para a FASE 9 | `chat-shell.test.ts` (aba oculta e preservada, nada cancelado ao sair da aba, indicador em qualquer aba), `chat-stream.test.ts` (trocar de conversa não cancela). O reaparecer como `interrupted` depois de fechar o app depende do WKWebView e da API reais |
| 3 Citações e abrir o PDF (FR-023 a FR-029, FR-033 a FR-036) | Automatizado, passou; tempo e PDF real do acervo no WKWebView ficam para a FASE 9 | `chat-citations.test.ts`, `chat-citation-cards.test.ts` (rótulos, marca de não verificada, nenhum "confirmado"/"fato", sem "Abrir PDF" para não encontrada); `chat-pdf-integration.test.ts` (botão só com o arquivo no disco, painel ao lado da conversa, `page` abre na página citada, `range` em `page_start`, `unknown` na primeira página sem inventar número, troca de cartão e de conversa); `chat-pdf.test.ts` (página fora do intervalo, erros de arquivo em português, atalhos, foco); `pdf_access.rs` (erros de arquivo). Pendente: SC-003 no WKWebView (tarefa 9.3.3) |
| 4 Conteúdo hostil e rede (FR-041, FR-042, SC-007, SC-011) | Automatizado, passou; PDF real do acervo no WKWebView fica para a FASE 9 | `chat-display-security.test.ts` (guarda de rede registra a tentativa, o teste não é vácuo), `plain-text.test.ts`, `security-config.test.ts`; `chat-pdf.test.ts` (o pdf.js é carregado com as opções do spike, worker local, sem rede nem anotações; o nome do documento nos rótulos do painel passa por `plainText`, tarefa 10.12). O spike da tarefa 5.2.5 usou PDFs gerados (MediaBox 200000, JavaScript com link URI, XFA, não-PDF) em Node, com 0 chamadas de rede; PDF real do acervo e WKWebView não foram feitos |
| 5 Custo e provedor (FR-017 a FR-022, SC-005) | Automatizado, passou; Ollama real e Claude Haiku real ficam para a FASE 9 | `chat-cost.test.ts` (quatro estados de custo, "local, sem custo", sem teto nem estimativa), `chat-provider.test.ts`, `chat-availability.test.ts` |
| 6 Chave e aviso (US4, SC-008) | Automatizado, passou | `chat-key-notice.test.ts` (campo de senha, só o sufixo, varredura de DOM, log e IPC, aceite por versão, aviso novo pede novo aceite), `src-tauri` `assistant::keychain::tests` |
| 7 Propostas (US5, SC-010) | Automatizado, passou | `chat-proposals.test.ts` (clique repetido gera uma chamada, 409, `read_only` sem botões, `failure.message`, sem polling); roundtrip no cenário 9 |
| 8 Gerir conversas (US6, SC-006) | Automatizado, passou | `chat-conversations.test.ts` (filtro por projeto, confirmação, cancelar não apaga, 409 `conversation_busy`, projeto arquivado somente leitura, 404) |
| 9 Roundtrip contra a API real | Executado na tarefa 8.2 (commit 181a233, opt-in `ARTIGO2MD_STACK=1`, projeto Compose isolado); nesta verificação o teste foi pulado por ser opt-in e os exemplos reais seguem em `desktop/src-tauri/target/chat-roundtrip-samples.json` | `desktop/src-tauri/tests/chat_roundtrip.rs`, `tests/test_chat_desktop_roundtrip.py`, `contract.test.ts` |
| 10 Teclado, foco e leitor de tela (FR-046) | Automatizado, passou; conferência com leitor de tela real fica para a FASE 9 | `chat-a11y.test.ts` (ordem de foco, nome acessível, uma região `aria-live`, anúncio de início, rodada e fim sem `text_delta`, diálogo, contraste 4,5:1 e 3:1, `prefers-reduced-motion`) |
| 11 README e aviso (FR-047, SC-012) | Automatizado, passou; aprovação do texto é do operador (FR-048) | `tests/test_readme_notice.py` (inclui, desde a tarefa 10.13, a conferência de que o README não diz mais que o visualizador está pendente), `tests/test_llm_notice.py` |
| 12 Endurecimento (research, Decision 12) | Automatizado, passou; `MediaBox` e `MAX_PDF_BYTES` com PDF real do acervo ficam para a FASE 9 | SSE com quadro sem fim, keep-alive mudo e quadro gigante (`sse.rs`, `test_sse.rs`), controles bidirecionais e rótulos imitando a interface (`plain-text.test.ts`, `chat-citation-cards.test.ts`), offsets inválidos e sobrepostos (`chat-citations.test.ts`), quinta geração simultânea (`the_fifth_generation_hits_the_local_cap_and_a_free_slot_reopens_it`); PDF por link simbólico, FIFO, pasta e arquivo que cresce depois da checagem (13 testes em `pdf_access.rs`); `MediaBox` gigante reduz o zoom efetivo até a área caber no teto, sem exceção (`chat-pdf.test.ts`) |

## 8.6.2 Rastreabilidade FR/SC contra os testes

Todas as linhas da tabela "Rastreabilidade FR/SC" do plan têm o teste citado existente e verde, exceto as que dependem de pessoas, de provedor real ou do WKWebView (FASE 9).

| Requisitos | Situação |
|------------|----------|
| FR-001 a FR-046 | Com teste existente e verde (arquivos citados no plan; FR-044 em `messages.test.ts` e `contract.test.ts`) |
| FR-047, SC-012 | Com teste (`tests/test_readme_notice.py`); revisão linha a linha é do operador |
| FR-048, FR-049, SC-009 | Sem teste de comportamento por natureza: pendência humana (tarefas 9.1 e 9.2); o modelo do registro tem teste (`tests/test_usability_test_doc.py`) |
| SC-001, SC-002, SC-004, SC-005, SC-006, SC-007, SC-008, SC-010 | Com teste existente e verde |
| FR-033 a FR-036 | Com teste existente e verde: `pdf_access.rs` (unidade Rust), `chat-pdf.test.ts`, `chat-pdf-integration.test.ts` |
| SC-003 | Lógica automatizada (`chat-pdf.test.ts`, `chat-pdf-integration.test.ts`); o tempo de até 2 s com PDF de 50 páginas no WKWebView é conferência manual do operador (tarefa 9.3.3) |
| SC-011 | Com teste: guarda de rede do PDF em `chat-pdf.test.ts`; `pdfjs-dist` 6.5.438 (versão exata) está em `desktop/package.json` e a conferência de licença e de `engines` foi registrada nas tarefas 5.1.2 a 5.1.6 |
| Contra provedores reais (Claude Haiku, Ollama) | Sem teste automatizado por desenho: conferência manual (tarefa 9.3) |

Conclusão: nenhum requisito está sem teste, exceto o que é humano por natureza (FASE 9: aprovação do aviso, teste de usabilidade com 5 pessoas, conferência com Claude Haiku e Ollama reais, SC-003 e leitor de tela no WKWebView com PDF real do acervo).
