# Research: desktop-projects

Documento do Phase 0 do `/plan` (feature-00c, onda-004, 2026-11-26). Não há `NEEDS CLARIFICATION` em aberto:
a spec fechou a pasta de dados e a porta (block-001/dec-009, **substituída em 2026-11-27 pela dec-052**: configuração única da
`desktop-stack-control`, Decision 10) e o "Processar" mínimo (block-002/dec-010). Nenhuma
decisão abaixo fixa eixo estrutural: a stack (Tauri 2 + Svelte 5 + TypeScript, núcleo Rust) já foi decidida no
`desktop-shell` (fonte: `desktop/package.json`, `desktop/src-tauri/Cargo.toml`); as escolhas aqui são de biblioteca e
de desenho dentro dessa stack.

Fontes lidas nesta etapa (só elas sustentam os fatos citados): `docs/specs/project-api/contracts/http-api.md`,
`docs/specs/project-api/contracts/configuration.md`, `docs/specs/container-stack/contracts/api-health.md`,
`src/artigo2md/api/routes/{projects,documents,jobs,results,status}.py`, `src/artigo2md/api/{security,paths,errors,export,app}.py`,
`src/artigo2md/infra.py`, `stack/.env.example`, `stack/compose.yaml`, `desktop/` (manifestos, `src-tauri/src/*.rs`,
`src/lib/*.ts`, `src/App.svelte`, `src/components/Viewer.svelte`), `docs/specs/desktop-shell/{plan.md,contracts/commands.md}`,
o registro local do cargo (`~/.cargo/registry/src/index.crates.io-*/`) e `desktop/src-tauri/Cargo.lock`.

## Decision 1: quem fala HTTP com a project-api — o núcleo Rust, não o webview

**Decision**: todas as chamadas à API saem do núcleo Rust (novo módulo `api_client.rs`), expostas à interface como
comandos Tauri. O webview continua sem nenhuma capacidade de rede: a CSP de `tauri.conf.json` **não muda**
(`connect-src ipc: http://ipc.localhost`) e `capabilities/default.json` continua com `"permissions": []`.

**Rationale**:
- FR-001 fica imposto num único ponto: o cliente só monta URLs `http://127.0.0.1:<porta>` (endereço fixo no código,
  porta da configuração da infraestrutura), sem redirecionamento e sem proxy (Decision 2). O webview, que renderiza Markdown não
  confiável, não ganha `connect-src` novo.
- A porta vem da configuração da infraestrutura (FR-021, `ARTIGO2MD_API_PORT`); a CSP é estática no `tauri.conf.json`, então liberar `fetch` no webview exigiria
  `connect-src http://127.0.0.1:*` (qualquer porta de loopback, inclusive Postgres e RabbitMQ da stack) — superfície
  maior que a necessária.
- Pedido sem `Origin` é aceito pela API como cliente nativo (fonte: `http-api.md`, "Regras gerais", linha "Origem";
  `src/artigo2md/api/security.py`, `OriginGuard`); o cliente Rust não envia `Origin`. Assim o app não depende de
  `ARTIGO2MD_API_ALLOW_DEV_ORIGIN` nem em `tauri dev` (origem `http://localhost:1420`, `tauri.conf.json` `devUrl`).
- `Host: 127.0.0.1:<porta>` é aceito (fonte: `security.py:41`, `_HOST_RE = ^(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?$`).
- Mantém o padrão do `desktop-shell`: "todo acesso ao disco e todo confinamento ficam no Rust; a interface só recebe
  dados já validados" (fonte: `desktop/src-tauri/src/lib.rs`, comentário do módulo).

**Alternatives considered**: `fetch` no webview com CSP ampliada (rejeitada pelos motivos acima);
`tauri-plugin-http` (acrescenta permissões de escopo de URL no webview e o mesmo `reqwest` por baixo — mais
superfície sem ganho).

## Decision 2: cliente HTTP — `reqwest` 0.13.5 sem recursos padrão

**Decision**: dependência direta nova `reqwest = { version = "=0.13.5", default-features = false, features = ["json"] }`.
O cliente é construído com `redirect::Policy::none()`, `no_proxy()`, timeout de conexão e de pedido e teto de bytes
lidos por resposta (constantes em `limits.rs`, ver plan.md "Limites").

**Rationale**:
- `reqwest 0.13.5` já está resolvido no `desktop/src-tauri/Cargo.lock` (dependência do `tauri` só para Android/iOS:
  `tauri-2.12.7/Cargo.toml`, seção `target.'cfg(any(target_os = "android", ...))'.dependencies.reqwest`), então a
  versão e o grafo já são conhecidos; no macOS ele passa a ser compilado.
- `default-features = false` desliga `default-tls`, `charset`, `http2` e **`system-proxy`** (fonte: `reqwest-0.13.5/Cargo.toml`,
  `[features] default = ["default-tls", "charset", "http2", "system-proxy"]`): sem TLS (só HTTP em loopback), sem
  ler proxy do sistema. HTTP/1 vem sempre, pela dependência `hyper` com `features = ["http1", "client"]` (mesmo arquivo).
- `rust-version` compatível com o `rust-version = "1.90"` do app: `reqwest` 1.85.0, `hyper-util` 1.85, `tokio` 1.85,
  `hyper` 1.63 (campos `rust-version` dos `Cargo.toml` no registro local).
- Comandos Tauri já são `async` sobre o runtime `tokio` do Tauri (fonte: `commands.rs`, `tauri::async_runtime`).

**Licenças (Princípio II, FR-032)** — lidas do campo `license` do `Cargo.toml` de cada crate no registro local
(`~/.cargo/registry/src/index.crates.io-1949cf8c6b5b557f/`), versões do `Cargo.lock`:

| Crate | Versão | Licença | Papel |
|-------|--------|---------|-------|
| reqwest | 0.13.5 | MIT OR Apache-2.0 | **direta nova** |
| hyper | 1.13.0 | MIT | transitiva |
| hyper-util | 0.1.21 | MIT | transitiva |
| http | 1.5.0 | MIT OR Apache-2.0 | transitiva |
| http-body | 1.1.0 | MIT | transitiva |
| http-body-util | 0.1.5 | MIT | transitiva |
| httparse | 1.10.1 | MIT OR Apache-2.0 | transitiva |
| tower | 0.5.3 | MIT | transitiva |
| tower-http | 0.6.11 | MIT | transitiva |
| tower-service / tower-layer | 0.3.3 / 0.3.3 | MIT / MIT | transitivas |
| tokio | 1.54.1 | MIT | transitiva (já usada pelo Tauri) |
| tokio-util | 0.7.20 | MIT | transitiva |
| bytes | 1.12.2 | MIT | transitiva |
| futures-core / futures-util / futures-channel | 0.3.34 | MIT OR Apache-2.0 | transitivas |
| base64 | 0.23.1 | MIT OR Apache-2.0 | transitiva |
| percent-encoding | 2.3.2 | MIT OR Apache-2.0 | transitiva |
| url | 2.5.9 | MIT OR Apache-2.0 | transitiva |
| pin-project-lite | 0.2.18 | Apache-2.0 OR MIT | transitiva |
| sync_wrapper | 1.0.2 | Apache-2.0 | transitiva |
| atomic-waker | 1.1.2 | Apache-2.0 OR MIT | transitiva |
| want / try-lock | 0.3.2 / 0.2.5 | MIT / MIT | transitivas |
| itoa / smallvec / socket2 / ipnet / log | 1.0.19 / 1.16.6 / 0.6.5 / 2.12.2 / 0.4.35 | MIT OR Apache-2.0 | transitivas |

Pendente de verificação na implementação (não afirmado aqui): o conjunto **exato** compilado para
`aarch64-apple-darwin` depois de acrescentar `reqwest`. A tarefa de implementação roda
`cargo tree -e normal --target aarch64-apple-darwin -i reqwest` e `cargo tree -e normal --target aarch64-apple-darwin`
e confere a licença de todo crate novo que apareça e não esteja na tabela; qualquer licença fora do Princípio II
(GPL/AGPL, copyleft fraco direto ou além do nível de arquivo) → bloqueio humano antes do commit. Nenhuma dependência
npm nova.

**Alternatives considered**: cliente HTTP/1.1 escrito à mão sobre `std::net::TcpStream` (zero dependência, mas parser
de resposta próprio — chunked, cabeçalhos, limites — é código de segurança a manter); `ureq` (não está no registro
local nem no lockfile: licença e grafo não verificáveis nesta etapa).

## Decision 3: nenhum caminho absoluto vem da interface — seleção por token

**Decision**: o diálogo nativo (pasta e arquivo PDF; a pasta de dados é escolhida pela `desktop-stack-control`, não por esta feature) é aberto pelo Rust, como o `open_folder` do
`desktop-shell` (fonte: `commands.rs`, `open_folder`, "a interface nunca informa o caminho (gate H1)"). O que a
pessoa escolheu (ou soltou na janela) fica guardado no `AppState` como **seleção pendente** com um `selectionId`
opaco; a interface recebe só `selectionId`, nomes de exibição e tipo dos itens, e depois chama
`add_selection(projectId, selectionId, mode)`. Seleções são de uso único e o Rust guarda no máximo as mais recentes
(constante `MAX_PENDING_SELECTIONS`).

**Rationale**: o webview renderiza Markdown não confiável; um XSS que escapasse do DOMPurify poderia chamar comandos.
Com tokens, nenhum comando aceita caminho absoluto, então um XSS não consegue fazer o app registrar ou copiar um
caminho arbitrário.

**Alternatives considered**: diálogo pelo plugin no webview (exige permissões `dialog:*` na capability e devolve o
caminho ao JS); arrastar e soltar pelo evento JS `tauri://drag-drop` (exige `core:event:allow-listen` e entrega os
caminhos absolutos ao webview).

## Decision 4: arrastar e soltar capturado no Rust

**Decision**: `lib.rs` registra `on_window_event` no `tauri::Builder` e trata `WindowEvent::DragDrop`
(`Enter { paths, position }`, `Over`, `Drop { paths, position }`, `Leave`; fonte: `tauri-runtime-2.12.4/src/window.rs:99`,
`tauri-2.12.7/src/app.rs:2197`). Em `Drop`, os caminhos viram uma seleção pendente (Decision 3);
`Enter`/`Leave`/`Drop` são repassados à interface por um `tauri::ipc::Channel` que a interface registra uma vez com o
comando `watch_drag_drop` (fonte do tipo: `tauri-2.12.7/src/ipc/channel.rs:188`, `Channel::send` na linha 458).
O destaque visual (FR-018) e a recusa fora de projeto ativo (FR-019) ficam na interface; sem projeto ativo aberto, a
interface descarta a seleção (`discard_selection`) e explica o motivo.

Correção de 2026-11-30: a decisão original registrava `on_webview_event` na janela principal e tratava
`WebviewEvent::DragDrop` (`tauri-2.12.7/src/webview/webview_window.rs:1648`). Na janela real o arrastar e soltar chega
como evento de janela e aquele tratador nunca era chamado; o código passou a usar `on_window_event` com
`WindowEvent::DragDrop` (tarefa 11.6.1 de `tasks.md`), e o texto acima descreve o código atual. [reconciled:updated 2026-11-30 evidence=desktop/src-tauri/src/lib.rs:115]

**Rationale**: mantém os caminhos soltos só no Rust e não exige permissão de evento no webview.

**Validado na implementação (tarefa 2.2, onda-009, 2026-11-26, sem abrir janela gráfica)**: `Channel` funciona com a
capability vazia (`capabilities/default.json`, `"permissions": []`), e a decisão é USAR `Channel` (o plano B abaixo fica só
como contingência). Evidências, todas observadas nesta onda:

1. Fonte de `tauri-2.12.7` (registro cargo local): `ipc/channel.rs`, `JavaScriptChannelId::channel_on`: mensagem JSON
   menor que `MAX_JSON_DIRECT_EXECUTE_THRESHOLD` (8192 bytes) segue por `webview.eval(...)`, sem comando IPC; a maior vai
   para a fila `ChannelDataIpcQueue` e a interface a busca por `plugin:__TAURI_CHANNEL__|fetch`. Em
   `webview/mod.rs` (`on_message`), a checagem de ACL de comandos de plugin tem a exceção explícita
   `request.cmd != crate::ipc::channel::FETCH_CHANNEL_DATA_COMMAND`, portanto esse comando interno não exige permissão. O
   argumento `Channel` é só uma string `__CHANNEL__:<id>` (`CommandArg for Channel`); a ACL vale para o nome do comando,
   não para argumentos. No lado JS, `@tauri-apps/api/core` 2.12.5 exporta `Channel` e o construtor só chama
   `transformCallback` (nenhum `invoke` de plugin); `connect-src ipc: http://ipc.localhost` da CSP cobre o `fetch`.
2. Teste Rust descartável com `tauri::test` (`features = ["test"]`, removido depois) usando
   `tauri::generate_context!()` real (o `tauri.conf.json` e a capability reais do projeto) e um comando com `Channel`:
   `test channel_small_message_with_empty_capability ... ok` (o comando devolveu `Ok` e o `channel_interceptor` viu a
   mensagem `0:{"n":1}`), `fetch OK, corpo: 20010 bytes` / `test channel_large_message_fetch_command_with_empty_capability
   ... ok` (mensagem de 20 000 bytes buscada por `plugin:__TAURI_CHANNEL__|fetch` e aceita), e o controle negativo
   `Err(String("event.listen not allowed. Permissions associated with this command: core:event:allow-listen, core:event:default"))`,
   que prova que a ACL estava ativa na mesma configuração. Resultado: `test result: ok. 3 passed; 0 failed`.
3. `Channel` exportado: `node_modules/@tauri-apps/api/core.d.ts:103 declare class Channel<T = unknown>`, versão
   `2.12.5` (`npm ci`).

**Limite da evidência**: o teste usa o `MockRuntime`; a entrega final da mensagem no WKWebView (o `eval` executado pelo
sistema) é o mecanismo padrão do Tauri, mas não foi observada com janela real (a máquina do operador não foi usada).
Plano B, sem permissão nova, caso a observação manual contradiga isto: comando de consulta `poll_drag_drop` /
`get_operation_progress` chamado pela interface a cada 200 ms enquanto houver arraste ou operação. Verificação manual
sugerida ao operador, opcional: `npm run tauri dev` e conferir que arrastar uma pasta para a janela destaca a área (a
primeira tarefa visível que usa o `Channel` é a 4.1.4).

## Decision 5: listagem recursiva de PDFs (FR-010)

**Decision**: módulo `pdf_scan.rs`, só `std::fs`: canoniza a raiz escolhida (`paths::canonical_root`, já existente),
percorre com pilha explícita, omite nomes iniciados por `.`, aceita `.pdf` sem diferenciar maiúsculas
(`paths::has_extension`, já existente), registra as subpastas sem permissão (caminho relativo) e os nomes que não são
UTF-8 (a API só aceita texto JSON) como ignorados, e devolve os caminhos absolutos montados a partir da raiz canonizada e
dos nomes exatos de `read_dir` (sem normalização Unicode). Progresso enviado a cada N itens (Decision 8).

**Atalhos simbólicos (decisão do operador, block-003 / dec-030, opção 2; revisa a versão anterior desta Decision, que
não seguia atalho algum e que era a recomendação do agente)**: para cada entrada que seja atalho (`symlink_metadata`),
`fs::canonicalize` do destino. (1) Erro (atalho quebrado ou ciclo, `ELOOP`/`NotFound`) → ignorado e contado em
`symlinksIgnored`. (2) Destino canônico fora da pasta escolhida → nunca seguido (`desktop-shell`, FR-030), contado. A
conferência "dentro da pasta" compara COMPONENTES do caminho canônico do destino com os da raiz canônica
(`Path::starts_with`, que opera por componentes; nunca prefixo de `str`). (3) Destino dentro: atalho de pasta não é
descido (o conteúdo já é alcançado pelo caminho real, o que também torna impossível o ciclo); atalho de arquivo vira
candidato só se o destino for arquivo regular `.pdf` e nenhum componente abaixo da raiz for oculto (senão ignorado e
contado). (4) Os candidatos entram num conjunto de caminhos canônicos: o PDF alcançado por dois caminhos aparece uma
vez só, e o registrado é o canônico. Arquivo avulso que é atalho: sem a regra de "dentro da pasta"; resolve e registra o
caminho canônico se o destino for arquivo regular `.pdf`. O caminho final passa por `has_unsafe_component`.

**Caminho enviado à API (conferido na fonte)**: sempre o canônico. `http-api.md` ("Regras de caminho") e `paths.py` só
exigem caminho absoluto sem `\0`, sem `.`/`..`/vazio e terminando em `.pdf`; o cadastro `in_place` não lê o disco, então
a API não rejeita nem distingue atalho. O worker (`jobqueue/output.py`, `check_pdf_path`) resolve o caminho e exige
arquivo regular. O canônico é aceito pelas duas camadas e não depende do que fariam com um atalho; no modo copiar os
bytes são lidos pelo caminho canônico.

**Rationale**: a regra segue a escolha do operador e preserva o limite já decidido pela fonte (nada fora da pasta). A
decisão sobre o caminho canônico evita que um atalho com nome interno aponte para fora; a comparação por componentes
evita o falso positivo de prefixo (`/a/pasta2` x `/a/pasta`); o conjunto de canônicos evita registro duplicado. Não
descer atalho de pasta para dentro elimina ciclos sem conjunto de `(dev, inode)`. `walkdir` está no lockfile mas não
traria nada além do que o `std` faz aqui.

**Alternatives considered**: ignorar todo atalho e informar a contagem (a opção 1 do block-003, recomendada pelo agente
e NÃO escolhida pelo operador); pasta ignora atalho e arquivo avulso aceita o destino (opção 3, não escolhida); descer
atalhos de pasta internos com conjunto de `(dev, inode)` visitados (mais código, mesmo resultado); `walkdir`
(dependência direta nova sem necessidade).

## Decision 6: cópia confinada e sem sobrescrita (FR-013 a FR-016)

**Decision**: módulo `copy.rs`.
1. Pasta de dados: o valor lido de `project_config::load` (`dataDir` da configuração da infraestrutura, já canonizado
   na escolha) é canonizado de novo no uso; inexistente, que não é diretório ou de caminho vazio → erro `dataDirUnavailable` antes de
   copiar (FR-021; regra aceita pelo operador, dec-057, 2026-11-28; "vazio" é o valor do caminho, não a pasta sem arquivos). Não existe o estado "pasta não configurada" (a infraestrutura sempre propõe `~/artigo2md-dados`).
2. Raiz da cópia: `<dataDir>/sources/<projectId>` (regra da API: `http-api.md`, "Regras de caminho";
   `src/artigo2md/api/paths.py`, `copied_sources_root`, `SOURCES_DIRNAME`). Criada com `create_dir_all`, depois
   canonizada e conferida, componente a componente, igual a `<dataDir canonizado>/sources/<projectId>` (nenhum atalho
   em `sources` nem no id).
3. Destino único por operação: pasta → `<raiz>/<nome da pasta>`, arquivo → `<raiz>/<nome do arquivo>`; se o nome já
   existe, `<nome>-2`, `<nome>-3`… (pasta criada com `create_dir`, que falha se existir; arquivo publicado sem
   sobrescrever). Nada existente é aberto para escrita.
4. Cada arquivo: escrito em `.<nome>.artigo2md-partial` aberto com `create_new`, `sync_all`, publicado com
   `fs::hard_link(parcial, final)` (falha com `AlreadyExists` em vez de sobrescrever) e o parcial removido. Falha no
   meio → parcial removido, arquivo listado como falho com o motivo (FR-016), segue para o próximo.
5. Subpastas do destino criadas uma a uma com `create_dir` e nomes vindos de `read_dir` (nunca `..` nem `/`);
   antes de escrever, o pai é canonizado e conferido sob a raiz da cópia (FR-014).
6. Registro na API **só depois** da cópia, com os caminhos das cópias (FR-013); fonte `folder` = pasta de destino,
   fonte `file` = arquivo de destino. Se a API recusar, as cópias ficam e a interface diz que ficaram sem registro
   (FR-016).

**Rationale**: `create_new` + `hard_link` dá "nunca sobrescreve" no nível do sistema de arquivos (FR-015) e
visibilidade atômica do arquivo final; o prefixo `.` deixa o parcial invisível para a própria listagem do app.
A API compara o prefixo de texto `<ARTIGO2MD_DATA_DIR_HOST>/sources/<project_id>/` (fonte: `paths.py`,
`check_copied_path`, `is_under`); o `stack/up.sh` exige `ARTIGO2MD_DATA_DIR` igual a `pwd -P` (fonte:
`configuration.md`, "stack/.env.example (acréscimos)"), então o app usa o caminho canonizado para coincidir.

**Alternatives considered**: `fs::rename` do parcial (sobrescreve o destino no macOS); escrever direto no nome final
com `create_new` (um arquivo parcial ficaria visível com nome final se o app fosse encerrado no meio).

## Decision 7: árvore do projeto montada no Rust (FR-022, FR-025, FR-026)

**Decision**: o comando `get_project_tree(projectId)` faz `GET /v1/projects/{id}/sources` e
`GET /v1/projects/{id}/documents`, agrupa os documentos por `source_id`, calcula o caminho relativo de cada
`path` em relação ao `path` da fonte (por componentes), confere a existência de cada arquivo no disco
(`Path::try_exists`, FR-025) e devolve a árvore já ordenada (pastas antes de arquivos, nome sem caixa e, no empate,
nome exato — o mesmo critério de `fs_tree.rs:78-80`). A interface recebe só nomes e caminhos relativos (Decision 3) e
renderiza filhos apenas das pastas expandidas, em lotes por quadro de animação.

**Rationale**: o Rust já conhece os caminhos absolutos e o critério de ordenação; a interface não precisa deles.
5 000 `try_exists` em `spawn_blocking` não bloqueiam a janela.
Documento cujo `path` não fica sob o `path` da fonte (não deveria ocorrer) aparece no primeiro nível da fonte, com o
nome do arquivo.

**Alternatives considered**: montar a árvore em TypeScript (exigiria mandar caminhos absolutos ao webview).

## Decision 8: progresso e responsividade (FR-017)

**Decision**: `add_selection` e `refresh_source` recebem um `Channel<OperationProgress>` e enviam
`{ phase: "listing" | "copying" | "registering", done, total }`; a listagem e a cópia rodam em `spawn_blocking`.
Uma operação de adicionar por vez (flag no `AppState`; segunda chamada → `operationInProgress`).

**Rationale**: SC-002 (1 000 PDFs em 10 s sem travar) e US5-7 ("n de total").

## Decision 9: lotes de registro (FR-011, US2-9)

**Decision**: o primeiro lote vai em `POST /v1/projects/{id}/sources`; os seguintes em
`POST /v1/projects/{id}/sources/{source_id}/documents`. Cada lote tem no máximo 10 000 caminhos
(`MAX_PATHS_PER_REQUEST = 10_000`, `src/artigo2md/api/paths.py:31`) **e** corpo serializado de no máximo
16 MiB (limite de corpo da API: `http-api.md`, "Regras gerais", linha "Corpo"); o Rust mede o JSON antes de enviar.

## Decision 10: configuração única da infraestrutura, sem configuração própria (FR-021)

**Decision** (dec-052, 2026-11-27; **substitui** a decisão anterior block-001/dec-009, que previa `settings.json`
`schemaVersion: 2` com `apiPort` e `dataDir` próprios, migração v1→v2, `pick_data_dir` próprio e o app sem ler o
`stack/.env`): a área "Projetos" não tem configuração própria. `settings.json` continua em `schemaVersion: 1`, sem
campo novo e sem migração. A pasta de dados e a porta da API vêm da configuração da `desktop-stack-control`, lida pelo
novo módulo `desktop/src-tauri/src/project_config.rs`: `load(&StackContext) -> ProjectConfig { data_dir, api_port }` e
`client_for`, que reutilizam `stack::config::get_stack_settings` (fonte: `project_config.rs`; `stack/config.rs`).
- Pasta de dados: `settings.data_dir` de `stack-settings.json` (espelho de `ARTIGO2MD_DATA_DIR` do `stack/.env`,
  corrigido a partir dele quando o `.env` existe; sempre preenchida; padrão `~/artigo2md-dados`,
  `DEFAULT_DIR_NAME` em `stack/data_dir.rs`). Escolha e validação são da stack-control (`pick_data_dir` dela, que
  devolve `StackSettings`; `stack/data_dir.rs::check`; erro `dataDirInvalid`).
- Porta: `ports.api` (`ARTIGO2MD_API_PORT` do `stack/.env`) ou, sem `.env`, `DEFAULT_API_PORT` (8778,
  `stack/env_file.rs`). A validação 1 a 65535 é a de `save_stack_settings` (`invalidStackSettings`/`invalidParams`).
- `.env` inválido devolve o erro `invalidParams` da infraestrutura, que nomeia só a variável; nenhum valor substituto.
- O app agora **lê** o `stack/.env`, mas só pelo código da stack-control e só as chaves `ARTIGO2MD_DATA_DIR` e
  `ARTIGO2MD_API_PORT`. SC-011 é verificado por testes em `project_config.rs` (sem `.env`: padrões; com `.env`: seus
  valores e espelho atualizado; porta inválida: `invalidParams`).
- "Restaurar padrões" das configurações do `desktop-shell` não mexe em pasta nem porta (não são mais configuração
  do app de projetos).

**Rationale**: a `desktop-stack-control` passou a ser a dona da pasta de dados e da porta (gera e edita o `stack/.env`);
manter uma segunda cópia própria criaria duas fontes que poderiam divergir e dois seletores de pasta. O operador
escolheu a configuração única.

**Alternatives considered**: manter `apiPort`/`dataDir` no `settings.json` v2 com migração (decisão anterior,
substituída); ler o `stack/.env` com código próprio (duplicaria o parser e as validações da stack-control).

## Decision 11: erros da API até a interface (FR-006)

**Decision**: o `AppError` ganha os códigos `apiUnavailable` (conexão recusada, timeout, resposta ilegível),
`apiError` (resposta 4xx/5xx), `dataDirUnavailable`, `operationInProgress` (compartilhado com a infraestrutura),
`selectionExpired`, `invalidName` e `projectArchived` (os códigos `dataDirMissing`, `invalidPort` e `invalidDataDir`
da versão anterior saíram com a dec-052); para `apiError` leva também `api: { status, code, message }`
com o corpo de erro da API (`{"error": {"code", "message"}}`, `http-api.md`, "Corpo de erro"). `detail` continua
`null`. A interface mostra a `message` da API quando o `code` está na tabela de `http-api.md` (mensagens em
português, sem senha nem pilha: `http-api.md`, parágrafo após "Fora da tabela") e uma mensagem genérica própria quando
o código é desconhecido ou o corpo não é o JSON esperado (inclui `405 method_not_allowed`).

## Decision 12: visualizador reaproveitado para resultados (FR-027 a FR-029)

**Decision**: `Viewer.svelte` passa a receber uma fonte de documento (`{ kind: "folder", path }` ou
`{ kind: "projectResult", documentId }`). No modo `projectResult` o conteúdo vem de `read_project_markdown`
(`GET /v1/documents/{id}/markdown`, resposta `text/markdown; charset=utf-8`, `routes/results.py:129-141`), com o mesmo
teto de 50 000 000 bytes do `desktop-shell` (`limits.rs`, `MAX_MARKDOWN_BYTES`) e a mesma regra de "não é texto"
(UTF-8 inválido); imagens relativas mostram "Imagem não disponível para resultados de projetos" sem chamar
`read_image`, imagens remotas continuam bloqueadas e todos os links ficam inativos. O pedido de Markdown só é feito
quando `last_result` não é nulo (FR-028).
