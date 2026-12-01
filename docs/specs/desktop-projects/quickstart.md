# Quickstart / Cenários de teste: desktop-projects

Pré-requisitos (fonte: `desktop/README.md`, `CLAUDE.md`, `docs/specs/project-api/contracts/configuration.md`):
Rust 1.90+, Node e `npm ci` em `desktop/`; para os cenários com a stack real, `stack/.env` com `ARTIGO2MD_DATA_DIR`
e `ARTIGO2MD_API_PORT` (padrão `8778`, `stack/.env.example:28`) e `sh stack/up.sh`. A área "Projetos" não tem configuração
própria (dec-052): a pasta de dados e a porta vêm da configuração da infraestrutura (`desktop-stack-control`, "Configurações"
> "Infraestrutura"); a porta é a `ARTIGO2MD_API_PORT` do `stack/.env` e, sem `.env`, o padrão `8778`.

Comandos de teste: `cd desktop/src-tauri && cargo test` (grava `target/contract-samples.json`), depois
`cd desktop && npm test`, e `uv run pytest` na raiz (gate do operador). Testes que exigem a stack no ar ficam atrás de
`ARTIGO2MD_STACK=1` (mesma variável dos testes de broker, `CLAUDE.md`; Princípio IV).

API simulada (testes automatizados): os testes Rust de `api_client.rs` sobem um servidor HTTP mínimo em
`127.0.0.1:0` (`std::net::TcpListener`, só nos testes) que devolve respostas fixas copiadas dos exemplos de
`http-api.md`; os testes de interface substituem `invoke` (vitest) e não fazem rede.

## Cenário 1: projetos — criar, renomear, arquivar, desarquivar (US1)

1. Stack no ar, app aberto → "Projetos" → 2. "Novo projeto", nome "Estudos" → 3. criar outro "estudos" →
4. renomear "Estudos" para "Leituras" → 5. arquivar "Leituras" → 6. ligar "Mostrar arquivados" → 7. desarquivar.

**Expected**: lista vazia em português no início; passo 3 recusado com "Já existe um projeto ativo com esse nome."
(mensagem do `ERRORS` da API); o aviso do passo 5 diz que processamentos não finalizados serão cancelados e, depois,
mostra quantos jobs foram cancelados quando `cancelled_job_ids` não é vazio; arquivado só aparece com o filtro;
tudo persiste após fechar e reabrir o app.

**Error case**: nome só com espaços → recusa local (`invalidName`), nenhum pedido HTTP (conferido no teste com
`invoke` simulado e no servidor simulado: zero pedidos).

## Cenário 2: indicar pasta no lugar (US2)

1. Pasta de teste: `a.pdf`, `B.PDF`, `.oculto.pdf`, `notas.txt`, `sub/c.pdf`, `trancada/` (sem permissão),
   `atalho-fora` → pasta externa com `d.pdf`, `atalho-dentro` → `sub`, `ref.pdf` → `sub/c.pdf` → 2. "Adicionar pasta…", escolher a pasta →
3. "Indicar no lugar".

**Expected**: registrados `a.pdf`, `B.PDF`, `sub/c.pdf` (caminhos absolutos exatos, a partir da raiz canonizada);
ignorados `.oculto.pdf` e `notas.txt`; `atalho-fora` não seguido e contado em `symlinksIgnored`; `atalho-dentro` (pasta para dentro) não é descido e `sub/c.pdf` aparece uma única vez (FR-046); um atalho de arquivo `ref.pdf` → `sub/c.pdf` também não gera segundo registro; `trancada` listada como inacessível; resumo com contagens de
`created`/`existing`/`rejected`.

**Error case**: pasta só com `notas.txt` → "A pasta não tem PDFs", nenhum `POST .../sources`.

## Cenário 3: atualizar pasta e idempotência (US2-6, SC-009)

1. Após o Cenário 2, acrescentar `sub/e.pdf` → 2. "Atualizar pasta".

**Expected**: só `sub/e.pdf` é enviado em `POST .../sources/{source_id}/documents`; documentos anteriores mantêm
`document_id`. Adicionar a mesma pasta de novo como fonte nova → todos em `existing`, nenhum documento duplicado.

## Cenário 4: lotes acima de 10 000 (US2-9)

1. Teste Rust com servidor simulado e 25 001 caminhos sintéticos.

**Expected**: 3 pedidos (10 000 + 10 000 + 5 001): o 1º em `POST .../sources`, os outros em
`POST .../sources/{source_id}/documents`; nenhum corpo acima de 16 MiB.

## Cenário 5: árvore e status (US3)

1. Servidor simulado com uma fonte `folder` `in_place`, uma `file` `copied` e documentos nos seis estados mais um
   `status` desconhecido; um documento cujo arquivo não existe no disco → 2. abrir o projeto → 3. expandir/recolher →
4. "Atualizar".

**Expected**: pastas antes de arquivos, ordem sem caixa; rótulos "Não processado", "Na fila", "Processando",
"Concluído", "Falhou", "Cancelado", "Status desconhecido" [reconciled:updated 2026-11-30 evidence=desktop/src/lib/messages.ts:199], cada um com marca distinta (teste confere texto e
classe/ícone, não cor); "Arquivo não encontrado no disco" no ausente; expandir não gera pedido; "Atualizar" gera
exatamente `GET .../sources` + `GET .../documents`. Troca de projeto durante a consulta: a resposta antiga é descartada.

**Desempenho (SC-003)**: projeto simulado com 5 000 documentos → árvore visível em até 3 s após a resposta
(medido no teste de componente e conferido manualmente com a stack).

## Cenário 6: abrir resultado (US4)

1. Documento com `last_result` não nulo → clicar → 2. documento sem resultado → clicar → 3. Markdown com imagem
   relativa, imagem `https://…` e link externo.

**Expected**: passo 1 chama `GET /v1/documents/{id}/markdown` e renderiza tabela e fórmula; passo 2 mostra "ainda
não há resultado" + status, **sem** pedido de Markdown, e oferece "Processar" se `not_processed`; passo 3: aviso
"Imagem não disponível para resultados de projetos", imagem remota bloqueada, link inativo; nenhuma conexão além de
`127.0.0.1`.

**Error case**: 404 `not_found` → a mensagem em português recebida da API, sem acréscimo da interface ("Arquivo não
encontrado" é só do 403 `path_not_allowed`) [reconciled:updated 2026-11-30 evidence=desktop/src/lib/api-errors.ts:59]; 404 `no_result` → "ainda não há resultado".

## Cenário 7: copiar para o projeto (US5)

1. Pasta de dados da infraestrutura inexistente → "Copiar para o projeto" → 2. em "Configurações" > "Infraestrutura",
escolher a pasta de dados (seletor da `desktop-stack-control`) → reiniciar o app → 3. copiar uma pasta com `x.pdf` e `sub/x.pdf` → 4. copiar de novo outra pasta com o mesmo nome → 5. copiar um PDF
   avulso `x.pdf`.

**Expected**: passo 1 recusa com `dataDirUnavailable` (a pasta configurada não está disponível; orienta conferir a pasta em
"Configurações"), nada copiado; passo 2 persiste pela infraestrutura (`stack-settings.json` e `stack/.env`), sem configuração
própria da área "Projetos"; passo 3 cria `<dataDir>/sources/<id>/<pasta>/x.pdf` e `.../sub/x.pdf` com bytes idênticos (teste compara
conteúdo) e original intacto (mtime e bytes); passo 4 cria `<pasta>-2/`; passo 5 cria `x.pdf` ou `x-2.pdf` sem
sobrescrever; o registro usa só caminhos sob `<dataDir>/sources/<id>/`.

**Error cases**: (a) arquivo sem permissão de leitura no meio → listado como falho, sem parcial no destino, os
demais registrados; (b) servidor simulado responde 422 ao registro → "as cópias ficaram na pasta de dados sem
registro"; (c) pasta de dados removida após configurada, que deixou de ser diretório ou com caminho vazio → `dataDirUnavailable` (regra aceita pelo operador, dec-057), "pasta configurada não está disponível", nada copiado;
(d) atalho simbólico plantado em `<dataDir>/sources/<id>` apontando para fora → cópia recusada (FR-014).

## Cenário 8: arrastar e soltar (US6)

1. Projeto ativo aberto → soltar uma pasta, um PDF e `notas.txt` → 2. escolher o modo → 3. soltar com a lista de
   projetos aberta.

**Expected**: destaque durante o arraste; pasta → fonte `folder`, PDF → fonte `file`, `notas.txt` listado como
ignorado; passo 3 → mensagem de ação indisponível e `discard_selection`, nada registrado.

## Cenário 9: Processar (US7)

1. Projeto com documentos `not_processed`, `pending` e `succeeded` → "Processar" no projeto → 2. "Processar" num
   documento `not_processed` → 3. servidor simulado responde 503 `broker_unavailable` com `job` → 4. projeto sem
   `not_processed`.

**Expected**: passo 1 envia exatamente `{"engine": "auto", "not_processed": true}` e mostra contagens de `enqueued`,
`skipped` (com a mensagem recebida) e `failed` (com `error_summary`), depois atualiza a árvore; passo 2 envia o pedido
**sem corpo**; passo 3 informa que o job ficou registrado como falho e pode ser enfileirado de novo, sem repetir;
passo 4: botão desabilitado com "Não há documentos para processar" e nenhum pedido; nenhum controle de motor,
cancelar job, tentar de novo, reprocessar ou acompanhamento de fila na tela com a aba "Arquivos" selecionada (a aba
"Processamento" é da `desktop-processing`, `docs/specs/desktop-processing/`) [reconciled:updated 2026-11-30 evidence=desktop/src/components/ProjectDetail.svelte:401]; nada é oferecido em projeto arquivado.

## Cenário 10: API indisponível e porta errada (FR-003, edge cases)

1. Stack desligada → abrir "Projetos" → 2. `ARTIGO2MD_API_PORT=9999` no `stack/.env` com a stack na `8778`.

**Expected**: mensagem em português citando `127.0.0.1:<porta>` (a porta devolvida por `check_api`, `ApiStatus.port`, vinda da
configuração da infraestrutura) e orientando conferir a stack e a porta em "Configurações", com "Tentar de novo"; a tela
"Arquivos" continua funcionando; nenhuma escrita tentada.

## Cenário 11: rede só em loopback (FR-001, SC-006)

1. Teste Rust: o cliente só aceita porta (não URL); servidor simulado responde `302` para `http://example.org/` →
2. teste de configuração: CSP e capability inalteradas (`desktop/tests/security-config.test.ts`) → 3. sessão manual
   completa observando conexões (`lsof -i -P -a -p <pid do app>` ou `nettop`).

**Expected**: o 302 não é seguido (vira `apiUnavailable`); CSP sem `connect-src` novo e capability com
`"permissions": []`; só conexões para `127.0.0.1:<porta>`.

## Cenário 12: Roundtrip End-to-End com a stack real (obrigatório — borda Rust ↔ project-api)

`ARTIGO2MD_STACK=1 cargo test --test api_roundtrip` (em `desktop/src-tauri/`), com a stack no ar e `ARTIGO2MD_DATA_DIR`
conhecido do teste (variável de ambiente do próprio teste, não passa por `project_config.rs`).

1. `POST /v1/projects` com nome único → 2. `POST .../sources` `folder` `in_place` com dois PDFs de uma pasta
   temporária → 3. `GET .../sources` e `GET .../documents` → 4. copiar um PDF para `<dataDir>/sources/<id>/` e
   registrar `file` `copied` → 5. `POST /v1/projects/{id}/jobs` com `{"engine": "auto", "not_processed": true}`
   (sem worker no ar: os jobs ficam `pending` ou `failed`) → 6. `POST .../archive` → 7. `POST .../unarchive`.

**Expected**: cada resposta **real** desserializa nos DTOs de `api_types.rs` (que ignoram campos desconhecidos) e
o teste compara o conjunto de chaves de cada objeto JSON recebido com as listas de `http-api.md`, "Representações"
(`Project`, `Source`, `DocumentStatus`, `Job`), e "Fontes e documentos" (`Document`, em `DocumentOutcomes`) — chave faltando ou com outro nome reprova; a contagem
de `enqueued + skipped + failed` bate com os documentos `not_processed` do passo 3.
