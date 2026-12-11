# Quickstart: Índice do acervo no app desktop (desktop-index)

**Feature**: `desktop-index` · **Plan**: [plan.md](./plan.md)

Pré-requisitos gerais: macOS Apple Silicon, repositório clonado e indicado em **Configurações > Pasta do repositório**,
`uv` e Docker com `docker compose` (`desktop/README.md`). Testes automáticos: `uv run pytest`, em `desktop/src-tauri`
`cargo test --locked` (com `~/.cargo/bin` no `PATH`) e, em `desktop/`, `npm test`, todos sem Docker, sem broker e sem
baixar modelos (FR-037). Cenários com Docker ou modelos reais são manuais ou opt-in (`ARTIGO2MD_STACK=1`,
`ARTIGO2MD_DB_TESTS=1`, `ARTIGO2MD_SLOW=1`).

## Cenário 1 — Preparar os modelos de indexação (US3, happy path)

1. Máquina sem registro `embedding-models.json` em `app_data_dir` → abrir **Infraestrutura > Primeira execução**.
2. Conferir a etapa "Modelos de indexação" em "pendente", com tamanho aproximado derivado do registro e o local
   `~/.cache/huggingface/hub`.
3. Acionar "Preparar modelos de indexação" → diálogo nativo → confirmar.
4. Acompanhar: modelo em download, modelos conferidos ("1 de 2", "2 de 2") e a hora da última mensagem; nenhuma barra
   nem percentual.
5. Fechar e reabrir o app.

**Expected**: etapa "preparados (último download concluído pelo app)"; nenhum download pedido na reabertura;
`embedding-models.json` com as duas revisões completas do registro.

## Cenário 2 — Download recusado por falta de espaço e download interrompido (US3, erro)

1. Com o teste Rust `index_models_refuses_when_free_space_is_short` (fake de `free_bytes` abaixo do total do registro):
   conferir que nenhum processo é lançado e que o passo traz `failure = diskFull` com o quanto falta.
2. Com o `FAKE_UV` em modo `interrupt` (sai 130 depois da primeira linha `Baixando ...`): conferir `failed` /
   `interrupted`, nenhum registro gravado e "Tentar de novo" disponível.

**Expected**: em nenhum caso `embedding-models.json` existe depois da falha.

## Cenário 3 — Iniciar, parar e órfão do worker de embeddings (US2)

1. Stack no ar, modelos preparados → **Infraestrutura > Workers** → "Iniciar worker de embeddings".
2. Conferir "iniciando" e depois "em execução" (linha ` — worker de embeddings em ` recebida) e as últimas mensagens nos
   detalhes, sem credencial.
3. Acionar "Iniciar" de novo → "já está em execução", nenhum segundo processo (`ps -ax | grep "artigo2md embed-worker"`).
4. "Parar worker de embeddings" → em até 60 s nenhum processo do grupo (`pgrep -g <pgid>` vazio).
5. Iniciar de novo e encerrar o app à força (`kill -9` no app) → reabrir.

**Expected**: na reabertura, "worker deixado pela sessão anterior" com "Parar" e "Continuar usando"; nenhum worker
novo iniciado; indicador da barra lateral não fica "parcial" por causa do worker de embeddings parado.

## Cenário 4 — Recusas e paradas inesperadas (US2, erros)

Testes Rust com `FAKE_UV` (mesmo padrão de `pool.rs:1034-1050`), um por saída: 3 → `embeddingsExtraMissing` (a
interface mostra `uv sync --extra embeddings` copiável), 4 → `credentials`, 5 → `topology`, 1 antes da linha de modelos
carregados → `modelsUnavailable` **e** `embedding-models.json` apagado, 1 depois dela → `failure`.

**Expected**: estado `crashed`, nenhum reinício automático, "Reiniciar" disponível; stack parada ou modelos pendentes
recusam antes de lançar processo.

## Cenário 5 — Amostra, carga completa e nova tentativa (US1, US4, US5, US6, happy path)

1. Projeto com mais de 5 aptos e sem índice → aba **Índice** do detalhe do projeto.
2. Conferir "nenhum documento indexado", "0 trechos pesquisáveis", "0 de N aptos indexados", sem porcentagem.
3. Worker de embeddings do app em execução → "Indexar" → texto "amostra de 5 documentos entre N aptos" → confirmar.
4. Acompanhar `done` de `total` do pedido `sample` (atualização em até 5 s) até o resultado da amostra com a estimativa
   rotulada.
5. "Indexar o restante" → diálogo com resumo e estimativa → cancelar (nada é enviado) → abrir de novo → confirmar.
6. Com documentos `failed`, "Tentar de novo os que falharam".

**Expected**: cada número da aba igual ao de `GET /v1/projects/{id}/index` no mesmo instante; nenhum documento fora da
amostra indexado antes da confirmação (SC-006).

## Cenário 6 — Erros da API na aba Índice (US1, US4, US5, erros)

Testes vitest com `api` simulado (padrão de `desktop/tests/project-detail.test.ts:5-19`):

- 409 `invalid_transition` no pedido de amostra → `message` exibida e status recarregado.
- 422 `validation_failed` na confirmação da carga completa (amostra substituída) → resultado da amostra recarregado e
  confirmação reaberta.
- 503 `index_queue_unavailable` → `message` + orientação de iniciar a infraestrutura.
- `apiUnavailable` durante o acompanhamento → "sem resposta", último valor mantido e marcado como não atual.
- Projeto arquivado → status legível, todas as ações desabilitadas com "o projeto está arquivado".
- Worker de embeddings do app parado → diálogo "Indexar mesmo assim"; recusar não chama `request_index_sample`.

## Cenário 7 — Roundtrip End-to-End contra a API real (opt-in)

Mesmo molde de `tests/test_chat_desktop_roundtrip.py` (desktop-chat) e `desktop/src-tauri/tests/processing_roundtrip.rs`:

1. `ARTIGO2MD_STACK=1 uv run pytest tests/test_index_desktop_roundtrip.py` (novo) sobe o projeto Compose isolado
   `artigo2md-it-<hex>` pela guarda de `tests/stack_isolation.py` (nunca a stack do usuário, `stack/up.sh`/`down.sh`, a
   imagem `artigo2md-api:local` nem as portas 5432, 5672, 8778 e 15672), prepara um projeto com documentos convertidos
   e roda, em `desktop/src-tauri`, `cargo test --locked --test index_roundtrip` (novo) com o ambiente da stack isolada.
2. O teste Rust chama, pelo `ApiClient` real, `GET /index`, `GET /index/documents`, `GET /index/sample-proposal`,
   `POST /index/sample` (sem corpo) e `GET /index/sample`; confere o conjunto de chaves de cada objeto contra o código
   da API (`src/artigo2md/api/routes/index.py`) e desserializa nos DTOs de `index_types.rs`.
3. Os exemplos reais recebidos ficam em `desktop/src-tauri/target/index-roundtrip-samples.json` e são conferidos pelos
   tipos da interface em `desktop/tests/contract.test.ts` (como os do chat).

**Expected**: chave faltando ou renomeada reprova; chave a mais é compatível e só é avisada; divergência é corrigida a
partir do código da API, nunca ajustando o DTO ao "esperado". Sem worker de embeddings na stack isolada, a amostra fica
em andamento (`finished = false`), o que também é conferido.

## Cenário 8 — Tudo local e sem credencial (US8)

1. Sessão completa (painel, preparar modelos, indexar, tentar de novo) com `nettop -p <pid do app>` ou `lsof -i -a -p
   <pid do app>`.
2. Conferir o registro `artigo2md.log` e `ps -axo args`.

**Expected**: conexões do app só para `127.0.0.1`; o único processo com conexão externa é o `--download-models`
confirmado; nenhuma senha em tela, registro ou lista de processos; o registro só com códigos, estados e contagens.

## Cenário 9 — Verificação manual com VoiceOver (US8-6, SC-011, FR-035) — pendência manual do operador

Roteiro preparado na tarefa 9.3.4; **não executado pelo agente** (exige VoiceOver ligado com o app aberto). A execução fica
como pendência do operador; o resultado é anotado no relatório da execução. Pré-requisito: app no ar com a infraestrutura
e o worker de embeddings (ou sem ele, para ouvir o aviso do passo 6), e um projeto com mais aptos que o tamanho da amostra.

1. Ligar o VoiceOver (`Cmd+F5`) e abrir o painel de infraestrutura. Percorrer a linha "Worker de embeddings" só com o
   teclado (`Tab`, `Shift+Tab`, `Espaço`/`Enter`): cada botão, estado e contagem tem de ser lido em português, com o nome do
   controle.
2. Iniciar e parar o worker. **Ouvir**: o anúncio do estado novo (região educada), sem repetir o estado a cada leitura
   periódica; uma parada inesperada é anunciada como alerta.
3. Preparar os modelos de indexação. **Ouvir**: modelo em download, modelo conferido, "concluído" ou a falha (alerta).
4. Abrir o projeto, selecionar a aba "Índice" (`Seta direita` entre as abas) e percorrer o status: cada contagem é lida
   com o seu rótulo ("Aptos", "Indexados", "Com falha"...) e a frase "X de Y aptos indexados".
5. Acionar "Indexar amostra". **Ouvir**: o resultado do pedido ("Pedido de amostra enviado para N documentos."), o início
   do pedido e o progresso **só** em mudança de estado, em marcos de 25% e na conclusão, com ao menos 10 s entre anúncios de
   progresso (parâmetros `[PROPOSTA]`: anotar se o ritmo incomoda ou se perde informação) — nunca a cada consulta de 2 s.
6. Com o worker parado, acionar a ação de novo: o diálogo "Não há como confirmar um consumidor da fila de indexação" é
   lido com título e descrição; `Tab` não sai do diálogo; `Esc` fecha e o foco volta ao botão que o abriu.
7. Com a amostra concluída, acionar "Indexar o restante": o diálogo de confirmação lê o resumo da amostra, a estimativa
   ("estimativa, não garantia") e, havendo falha, a taxa e os documentos falhos **antes** do botão de confirmar.
8. Desligar a API (ou parar a stack) com a aba aberta e um pedido em curso. **Ouvir**: "Sem resposta" (região educada) e,
   ao voltar, "A API voltou a responder."; o valor antigo não é lido como atual.
9. Na lista de documentos, marcar documentos com falha (cada caixa é lida com "Selecionar documento: <caminho>") e acionar
   "Tentar de novo os selecionados": o resultado é anunciado ("Nova tentativa pedida para N documentos.").
10. Alternar "Indexar automaticamente os documentos novos": o anúncio informa o valor devolvido pela API ("ligada" ou
    "desligada"); com erro, o valor anterior é mantido e a mensagem é anunciada como alerta.

**Expected**: toda mudança dinâmica acima é anunciada em português na região correta (educada para estado e progresso,
alerta para erros), sem repetição a cada consulta; todos os controles são operáveis sem mouse; nenhum estado depende só de
cor. Registrar no relatório: versão do macOS, quem executou, data e o que foi ouvido de diferente do esperado.

## Registro de validação dos cenários 1 a 7 (tarefa 9.4.3)

Execução desta rodada (sem Docker, sem broker e sem baixar modelos; Princípio IV). "Validado" = coberto por teste
automatizado que rodou verde nesta rodada; "pendente" = exige Docker, modelos reais ou VoiceOver e fica para o operador.

| Cenário | Validado por teste automatizado | Pendente (manual / opt-in) |
|---------|----------------------------------|----------------------------|
| 1 — Preparar os modelos | `desktop/tests/infra-index-models.test.ts` e os testes de `stack/index_models.rs` com programa fake | Download real dos modelos (rede, ~GB) com `--download-models` |
| 2 — Download recusado / interrompido | Mesmos testes: falta de espaço, interrupção e `HF_ENDPOINT` recusado, com fakes | Falta de espaço e queda de rede reais |
| 3 — Iniciar, parar e órfão do worker | `desktop/tests/infra-embed-worker.test.ts` e `stack::embed_worker::tests` (37 testes, inclusive paradas com filho vivo) | Worker real com modelos reais e `ps` |
| 4 — Recusas e paradas inesperadas | Mesmos testes (modos `kill`, `unexpected-*`, `extra`, `memory`) | Memória real insuficiente |
| 5 — Amostra, carga completa e nova tentativa | `desktop/tests/index-panel.test.ts`, `index-actions.test.ts`, `index-full-load-dialog.test.ts`, `index-document-list.test.ts`, `index-auto.test.ts` (API simulada) | Fluxo completo contra a stack e o worker reais |
| 6 — Erros da API na aba Índice | `desktop/tests/index-errors.test.ts`, `index-actions.test.ts` (409, 422, 503), `index-panel.test.ts` (503, arquivado) | Erros provocados na API real |
| 7 — Roundtrip contra a API real | `desktop/src-tauri/tests/index_roundtrip.rs` compila e é pulado sem `ARTIGO2MD_STACK=1` (nenhuma rede tocada) | Execução opt-in em projeto Compose isolado (`tests/test_index_desktop_roundtrip.py`, `ARTIGO2MD_STACK=1`) e `contract.test.ts` com as amostras reais |
| 8 — Tudo local e sem credencial | `desktop/src-tauri/tests/index_local_only.rs` (9.2.1), `embed_worker::tests::the_injected_password_never_reaches_the_lines_or_the_wire` (9.2.2) e `index_commands::tests` do registro (9.2.3) | Sessão real com `nettop`/`lsof`, `artigo2md.log` e `ps -axo args` (9.2.4) |
| 9 — VoiceOver | Políticas das regiões ao vivo em `index-panel.test.ts` e `index-a11y.test.ts` | Execução com VoiceOver pelo operador |
