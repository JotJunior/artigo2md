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
