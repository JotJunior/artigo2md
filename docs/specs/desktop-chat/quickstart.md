# Quickstart e cenários de teste: desktop-chat

**Feature**: `desktop-chat` | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

Pré-requisitos (de `CLAUDE.md` e `desktop/README.md`): `uv sync --extra dev --extra queue`; em `desktop/`, `npm ci`; Rust com `~/.cargo/bin` no `PATH`. Ordem de teste do desktop: `cargo test --locked` em `desktop/src-tauri` **antes** de `npm test` em `desktop/` (o `cargo test` grava `src-tauri/target/contract-samples.json`, lido por `contract.test.ts`). Testes que exigem Docker são opt-in (`ARTIGO2MD_STACK=1`) e só falam com o projeto Compose isolado `artigo2md-it-<hex>` (`tests/stack_isolation.py`); **nunca** usar `stack/up.sh`/`down.sh`, a imagem `artigo2md-api:local` nem as portas 5432, 5672, 8778 e 15672 da stack do usuário. Os provedores reais (Claude Haiku e Ollama) são conferência manual do operador; os testes automatizados usam `tests/fake_llm.py` e `desktop/src-tauri/src/test_sse.rs`/`test_http.rs`.

## Cenário 1 — Perguntar e ver a resposta chegando (US1, FR-010, FR-011, SC-001, SC-002)

1. Subir o servidor SSE falso com `message_started`, três `text_delta`, dois `tool_round` e `message_final` → 2. na aba "Assistente", criar conversa (título em branco) e enviar uma pergunta → 3. conferir que o texto cresce a cada `text_delta`, que "Consultando o acervo, rodada N" aparece entre as rodadas e some no `message_final` → **Expected**: texto final = concatenação dos deltas; indicação de progresso removida no `message_final` em 100% das respostas com `tool_round`; intervalo recebimento→tela medido no teste <= 1 s (SC-001).
- **Erro**: pergunta vazia ou com 4001 caracteres → **Expected**: explicação em português, nenhuma chamada à API, rascunho preservado.

## Cenário 2 — Segundo plano e barra de status (Q2, FR-002, FR-003)

1. Iniciar uma resposta longa (servidor falso com atraso) → 2. trocar para outra conversa e depois para a aba "Arquivos" → 3. voltar → **Expected**: a geração não foi cancelada, a barra de status indicou geração o tempo todo, o texto recebido enquanto ausente está na tela e o rascunho/rolagem foram preservados.
- **Erro**: fechar o app durante a geração → **Expected**: nenhum `cancel` enviado; ao reabrir, a mensagem aparece `interrupted` com o texto parcial.

## Cenário 3 — Citações e abrir o PDF no painel (US2, US7, Q4, SC-003, SC-004)

1. Resposta com duas citações `verified` em páginas diferentes, uma `unverified` e uma com `page_kind = unknown` → 2. conferir os rótulos ("recuperado nesta conversa; confira o conteúdo") e a marca diferente da não encontrada → 3. acionar "Abrir PDF" → **Expected**: painel ao lado da conversa abre o documento correto na página `page_start` (primeira página se `unknown`), mostra `passage.text` ao lado, sem nova aba nem janela; nenhum texto usa "confirmado" ou "fato" (teste de inspeção do texto exibido); "Abrir PDF" não existe para `unverified`.
- **Erro**: arquivo apagado do disco → **Expected**: botão ausente/mensagem "O arquivo não está mais no disco"; arquivo corrompido, protegido por senha ou página acima do total → mensagem própria em português e, no último caso, abre na última página.
- **Conferência manual (SC-003)**: PDF de 50 páginas no WKWebView real, tempo de abertura na página <= 2 s; resultado anotado pelo operador.

## Cenário 4 — Conteúdo hostil e rede (FR-041, FR-042, SC-007, SC-011)

1. Resposta, `passage.text` e `reason` contendo `<script>`, `<img src=https://x>`, `<iframe>` e link → 2. com o guarda de rede ativo (`fetch`, `XMLHttpRequest`, `WebSocket` interceptados, como em `desktop/tests/infra-components.test.ts`) → **Expected**: tudo aparece como texto, nada executa, nenhuma requisição, nenhum link abre sozinho. Abrir um PDF com link e recurso remoto embutidos → **Expected**: nenhuma requisição e nenhum link ativado.

## Cenário 5 — Custo e provedor (US3, FR-017 a FR-022, SC-005)

1. Conversas respondidas por provedores com custo `computed`, `unknown`, `unavailable` e `local_zero` → 2. **Expected**: total = `cost.computed_usd`; as demais em contagens separadas; "local, sem custo" para só Ollama; nenhum teto nem estimativa. Trocar o provedor (`assistant_provider_set`) → **Expected**: `PUT /v1/assistant/settings` preserva `remote_model` e `local_model`; cada resposta mostra `provider` e `model` próprios.
- **Erro**: Ollama não instalado → **Expected**: opção indisponível com atalho ao guia; Claude Haiku continua escolhível.

## Cenário 6 — Chave e aviso (US4, SC-008)

1. Sem chave: abrir a aba → **Expected**: explicação e atalho às Configurações, nenhuma pergunta enviada. Salvar uma chave de teste → **Expected**: só "terminando em `<suffix>`"; teste varre tudo o que o app emite (telas, erros, log, texto copiável) e não acha o valor. Aceitar o aviso (`version` exibida) → disponibilidade passa a `ready`. Remover a chave → volta a "indisponível: falta a chave". Aviso com versão nova → novo aceite.
- **Erro**: Keychain indisponível → "Não foi possível guardar a chave com segurança.", nada gravado em outro lugar.

## Cenário 7 — Propostas (US5, Q5, SC-010)

1. Resposta com proposta `convert` pendente → 2. clicar "Confirmar" três vezes rápido → **Expected**: no máximo um job; cartão mostra `confirmed` e o status do `job` da resposta, rotulado "visto às HH:MM", sem polling; reabrir a conversa relê o `job`; link leva à área de processamento do projeto. "Recusar" → `declined`, nenhum job. Conversa `read_only` → sem botões. Confirmação que termina `failed` → mostra `failure.message`.

## Cenário 8 — Gerir conversas (US6, SC-006)

1. Criar três conversas, filtrar por projeto, apagar uma com confirmação → **Expected**: as outras duas permanecem após reiniciar o app; cancelar o diálogo não apaga; conversa com geração ativa → "cancele a resposta antes de apagar" (409). Conversa de projeto arquivado → histórico legível, envio desabilitado com a explicação de 409 `project_archived`.

## Cenário 9 — Roundtrip End-to-End contra a API real (obrigatório: borda backend↔frontend)

**Pré-condição**: `ARTIGO2MD_STACK=1`, projeto Compose isolado `artigo2md-it-<hex>` no ar, `fake_llm` como provedor (nenhum provedor real).

1. O teste Rust `desktop/src-tauri/tests/chat_roundtrip.rs` chama **de fato** `conversation_create`, `chat_send` (lendo o SSE real), `conversation_messages`, `proposal_confirm`/`proposal_decline`, `conversation_drop` contra a API em container → 2. captura o payload real de cada resposta e o grava em `src-tauri/target/contract-samples.json` → 3. `desktop/tests/contract.test.ts` compara o shape com as representações de `chat-http.md` (campos usados pelo app, `snake_case`, tipos). **Expected**: nenhum campo divergente; nenhum teste parseia só fixture. Sem `ARTIGO2MD_STACK=1`, o teste é pulado e as fixtures de unidade são **geradas a partir dos exemplos do contrato**, não inventadas.

## Cenário 10 — Teclado, foco e leitor de tela (FR-046)

1. Percorrer só com o teclado a aba: faixa de ícones, lista, criação, mensagens, cartões, campo de pergunta, "Parar", painel do PDF → **Expected**: ordem de foco previsível, todo controle com rótulo; a região `aria-live="polite"` anuncia o início e o fim da resposta e cada rodada de ferramenta, e **não** cada `text_delta` (teste conta os anúncios).

## Cenário 11 — README e aviso (FR-047, SC-012)

1. Comparar linha a linha a seção do assistente do `README.md` com o aviso da API (`GET /v1/assistant/notice`) e com a Constitution (Princípio I) → **Expected**: com Claude Haiku saem só pergunta, histórico e trechos recuperados; arquivo original e Markdown completo nunca saem; com Ollama nada sai; o visualizador de PDF é local; nenhuma afirmação contradiz o aviso aprovado (a aprovação do texto é do operador, FR-048).

## Cenário 12 — Endurecimento (research, Decision 12)

1. PDF por link simbólico para fora da fonte, FIFO/dispositivo e arquivo que cresce depois da checagem → **Expected**: recusados, sem `path` na mensagem nem no log. 2. Citação com `start`/`end` fora de faixa, sobrepostos ou em pares substitutos → **Expected**: "referência não posicionada", sem marca inline errada. 3. SSE com quadro sem fim, keep-alive mudo por mais de 45 s e `text_delta` gigante → **Expected**: `transport_lost`, rascunho preservado. 4. Texto do modelo e `document_name` com controles bidirecionais e rótulos imitando a interface ("Verificado") → **Expected**: controles removidos, nenhum rótulo parece da interface. 5. PDF com `MediaBox` gigante → **Expected**: zoom efetivo reduzido, sem travar. 6. Quinta geração simultânea (teto local de 4) → mensagem em português.

## Conferências manuais do operador (não simuladas pelo agente)

Aprovação do texto final do aviso (FR-048); teste de usabilidade com 5 pessoas (FR-049, SC-009); conferência com Claude Haiku (chave real) e Ollama reais; SC-003 no WKWebView real.
