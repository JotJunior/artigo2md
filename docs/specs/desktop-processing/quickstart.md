# Quickstart: desktop-processing

**Feature**: `desktop-processing` | **Date**: 2026-11-28 | **Spec**: [spec.md](./spec.md)

Testes automáticos sem stack: `cd desktop/src-tauri && cargo test` (servidores simulados em `127.0.0.1:0`:
`test_http.rs` herdado para respostas fechadas e `test_sse.rs` novo para quadros SSE espaçados no tempo) e
`cd desktop && npm test` (vitest, `invoke`/`Channel` simulados). Roundtrip com a stack real: só com
`ARTIGO2MD_STACK=1` (Constitution IV). Valores de ids/datas nos cenários são de teste.

## Cenário 1 — Monitor ao vivo (US1, happy path)

1. API simulada: A1 devolve 3 documentos (`running`, `running`, `pending`) com `latest_job_id` 11, 12, 13; A3
   devolve os jobs com `requested_engine`; A2 envia `progress` (job 11, attempt 1), `warning` (job 12),
   `job_state running` (job 13) e `job_state succeeded` (job 11), um por vez com intervalo.
2. Abrir o projeto → aba "Processamento".
3. **Expected**: três linhas com status em português e marca não só de cor, motor pedido e hora; a linha 11 mostra a
   mensagem e "tentativa 1" sem percentual; a 12 mostra o aviso e segue "em processamento"; a 13 passa a
   "em processamento"; a 11 sai dos ativos e aparece em "finalizados nesta sessão" como concluída. Cada evento
   reflete em ≤ 2 s (SC-001). Pedidos feitos: exatamente A1, A3 ×3, A2.

## Cenário 2 — Fluxo interrompido e reconexão (US1-6/7/8)

1. O servidor SSE fecha a conexão depois do primeiro evento; volta a aceitar após 3 s.
2. **Expected**: "Acompanhamento ao vivo interrompido"; novas tentativas com espera crescente (1 s, 2 s, …);
   ao reconectar, A1 é refeito e o estado é reconciliado em ≤ 10 s depois de a API voltar (SC-002).
3. Variante 404 `not_found` na reconexão → aviso de projeto inexistente, volta à lista, nenhuma nova tentativa.
4. Variante 503 `too_many_streams` → mensagem em português + "Tentar de novo"; "Atualizar" continua refazendo A1.

## Cenário 3 — Troca de projeto (FR-009)

1. Monitor do projeto A aberto; abrir o projeto B; o servidor de A ainda envia eventos.
2. **Expected**: o fluxo de A é abortado (uma só conexão SSE aberta no servidor simulado); nenhum evento de A
   aparece em B; lote com `generation` antiga é descartado.

## Cenário 4 — Cancelar (US2)

1. Job 21 `running`. Clicar "Cancelar" → confirmar.
2. **Expected**: um único A4 (botão desabilitado durante o pedido); linha passa a "cancelado"; um `progress`
   tardio do job 21 não a reverte (FR-013).
3. Error case: A4 responde 409 `invalid_transition` → mensagem da API em português, A1 refeito, status real exibido.

## Cenário 5 — Histórico (US3)

1. Documento com 230 eventos e três jobs (um `succeeded` com duas tentativas, um `failed`, um `cancelled`).
2. Selecionar o documento na árvore (aba Processamento).
3. **Expected**: 100 eventos com tipo traduzido; "Carregar mais" pede `offset=100` e depois `offset=200`, sem
   repetir nem pular; jobs listados a partir dos `job_id`; expandir um job faz A3 + A5 só daquele job; tentativa
   mostra motor, segundos, nota exatamente como recebida (ex.: 87,5), "aceita"/"não aceita" de `accepted`,
   tabelas, caracteres por página e `issues`; tentativa com `quality` nulo mostra "Sem nota de qualidade" e o
   `error`; o job vigente aparece como "Resultado vigente" com `warnings` e "Abrir Markdown" (abre o `Viewer`
   herdado na aba "Arquivos").
4. Error case: A5 de um job responde 503 → mensagem naquela parte, o resto continua exibido (FR-019).

## Cenário 6 — Tentar de novo e reprocessar (US4)

1. Documento `failed` cujo último job pediu `docling`. "Tentar de novo".
2. **Expected**: A1 → A3 → A9 com corpo exatamente `{"engine":"docling"}`; documento passa a `pending`.
3. "Reprocessar com outro motor…" num `succeeded` → lista com exatamente os 5 motores → escolher `markitdown` →
   confirmar → A9 com `{"engine":"markitdown"}`; o resultado vigente anterior segue no histórico.
4. Error cases: 409 `active_job_exists` → mensagem + reconsulta; 503 `broker_unavailable` com `job` falho →
   "a fila está fora do ar e o job ficou registrado como falho", documento `failed`; 422 `validation_failed` →
   mensagem recebida. Documento `running` ou projeto arquivado → ações ausentes.

## Cenário 7 — Exportar zip (US5)

1. Projeto com resultados. "Exportar Markdown (.zip)" → diálogo nativo (simulado nos testes) sugere
   `projeto-<id>.zip` → confirmar.
2. **Expected**: A10 feito só depois do diálogo; arquivo gravado idêntico byte a byte ao corpo servido (SC-006);
   "Exportação concluída" com o tamanho e a nota sobre o `LEIA-ME.txt`; ação desabilitada durante.
3. Error cases: diálogo cancelado → nenhum pedido; conexão cortada no meio → nenhum arquivo no destino nem
   temporário restante; 409 `export_in_progress`, 413, 503 `data_dir_*`, 404 `no_result` → mensagem em português,
   nada gravado.

## Cenário 8 — Conformidade de rotas e loopback (SC-008)

1. Teste Rust percorre todos os comandos contra o servidor simulado e captura método, alvo e corpo.
2. **Expected**: todo par método+caminho está na tabela de `contracts/project-api-usage.md`; todo `engine` enviado
   ∈ os 5 valores; `Host` é `127.0.0.1:<porta>`; sem `Origin`; nenhum redirecionamento seguido; proxy ignorado
   também no cliente de streaming.

## Cenário 9 — Roundtrip End-to-End (stack real, `ARTIGO2MD_STACK=1`)

> **Estado: EXECUTADO em 2026-11-28** pela coordenadora, a pedido do operador, em stack DESCARTÁVEL (`launch_stack` de `tests/test_stack_integration.py`, projeto compose `artigo2md-it-aebb8768`, imagem da API reconstruída do código desta worktree, removida ao final), não na stack do operador. Resultado relatado pelo operador. Precondição: projeto com um documento convertido por worker real (docling, nota 100.0). Em `desktop/src-tauri`, todas com rc=0: `cargo test --test api_roundtrip`: 2 passed; `ARTIGO2MD_STACK=1 ARTIGO2MD_PROJECT_ID=<id> cargo test --test processing_roundtrip`: 2 passed em 20.05 s; o mesmo com `ARTIGO2MD_ROUNDTRIP_ENQUEUE=1` e filtro `processing_reads_and_live_stream`: 1 passed em 20.03 s, e o documento voltou a `succeeded` depois do job pedido. Nenhum aviso de divergência de shape na saída.
>
> **Continuam NÃO EXECUTADOS** (block-001 / dec-038): o percurso manual dos cenários 1 a 7 na janela do app, que só têm cobertura por testes com API e SSE simulados, e as medições de SC-001 e SC-002.

1. Stack no ar (`stack/up.sh`), um projeto com ao menos um documento convertido criado pela API.
2. Teste Rust gated por `ARTIGO2MD_STACK=1`, com a porta da variável de ambiente `ARTIGO2MD_API_PORT` (padrão `8778`; `desktop/src-tauri/tests/processing_roundtrip.rs:119`): chama A1, A3, A5, A11, A8, A6, abre A2
   por 20 s (mais que o keep-alive de 15 s, `live.py:33`) e A10 para um arquivo temporário.
3. **Expected**: os payloads reais desserializam nos DTOs de `processing_types.rs` sem erro (shape real =
   contrato); A2 entrega ao menos um `: keep-alive` sem quebrar o parser nem encerrar por `read_timeout`; o zip gravado tem o tamanho do
   `Content-Length`. Divergência de shape = falha do teste (não ajustar o DTO ao "esperado" sem a fonte).
