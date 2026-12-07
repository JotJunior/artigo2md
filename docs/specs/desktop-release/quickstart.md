# Quickstart / Cenários de teste: desktop-release

**Feature**: `desktop-release` · **Plano**: [plan.md](./plan.md) · **Pesquisa**: [research.md](./research.md)

> Comandos marcados com **(novo)** só existem depois do `execute-task`. Nomes de botões da janela vêm das specs anteriores citadas; o que não foi observado fica para o operador registrar no campo "Resultado observado".

## 1. Teste ponta a ponta automatizado (US1)

### Pré-requisitos

Mac Apple Silicon, Docker com `docker compose`, `uv sync --extra dev --extra queue` feito, imagens da stack presentes (`stack/up.sh` já executado uma vez) e modelos preparados (`uv run artigo2md models status --json` sem pendência). O teste não baixa imagens nem modelos.

### Cenário 1.1 — Roundtrip ponta a ponta (happy path)

1. `cd desktop/src-tauri` → 2. `ARTIGO2MD_STACK=1 cargo test --test e2e_flow -- --ignored` **(novo)** → 3. observar as seis etapas na saída. O lote tem N PDFs válidos, com N maior que o número de workers (mínimo 3 com 2 workers), mais 1 inválido de propósito; N é a constante de `tests/make_e2e_pdfs.py` e é registrado aqui depois da tarefa 5.1: N = 4 (`VALID_PDF_COUNT` em `tests/make_e2e_pdfs.py`, tarefa 5.1).
**Expected**: as seis etapas (subir a stack; criar o projeto; adicionar a pasta; processar em paralelo; conferir o histórico; abrir o Markdown) terminam verdes; o teste viu mais de um job em `running` ao mesmo tempo; o Markdown lido pelo núcleo do app é idêntico ao arquivo gravado; ao final não resta container, volume nem worker do projeto do teste (`docker compose ls`, `docker volume ls`) e a stack real, se estava no ar, continua igual. Antes e depois, comparar os containers e volumes do projeto real `artigo2md` (nomes e ids iguais), o `git status --porcelain` do checkout (igual ao de antes) e a listagem da pasta de dados real, se existir (caminho lido da configuração do app); a pasta temporária do teste não existe mais.

### Cenário 1.2 — PDF inválido no lote

1. Rodar o cenário 1.1 (o lote já inclui um arquivo inválido de propósito).
**Expected**: o histórico registra a falha desse documento (`job_failed`) e os demais terminam em `succeeded`; o teste não é considerado quebrado por esse arquivo.

### Cenário 1.3 — Sem opt-in

1. `cd desktop/src-tauri` → 2. `cargo test`.
**Expected**: `e2e_flow` aparece como ignorado, com o motivo; nenhuma chamada a Docker nem à rede.

### Cenário 1.4 — Docker parado (erro)

1. Parar o Docker → 2. rodar o comando do cenário 1.1.
**Expected**: falha cedo na etapa 1 com mensagem em português dizendo o que falta; nenhum processo de worker nem pasta temporária restante.

### Cenário 1.5 — Modelos ausentes (erro)

1. Numa máquina sem modelos preparados, rodar o comando do cenário 1.1.
**Expected**: falha antes de processar, com mensagem em português orientando o passo "Preparar modelos"; nenhum download.

### Cenário 1.6 — Execução interrompida por sinal (resíduos)

1. Rodar o comando do cenário 1.1 e interrompê-lo (`Ctrl-C` ou `kill`) durante o processamento → 2. rodar o comando de novo.
**Expected**: o guarda cobre pânico, não interrupção externa; a execução seguinte reporta os resíduos do projeto `artigo2md-e2e-*` anterior (containers, volumes, pasta temporária) e os remove antes da etapa 1, só os que casam com o padrão do teste e passam pela guarda de nome (cenário 1.7).

Limpeza manual equivalente: listar com `docker compose ls` e `docker volume ls`; para cada projeto cujo nome começa com `artigo2md-e2e-`, rodar `docker compose -p <nome-desse-projeto> down --volumes --remove-orphans` com o nome explícito, e apagar a pasta temporária do teste. Nunca rodar `down --volumes` sem `-p` e nunca com o nome do projeto real do app.

### Cenário 1.7 — Guarda de nome do projeto (S-1)

1. Rodar o teste da função de guarda (sem Docker) com o nome de projeto `artigo2md`, e com um nome que não casa com `artigo2md-e2e-*`.
**Expected**: a guarda recusa a limpeza, não chama `down --volumes` e diz em português que recusou e por quê, sem imprimir senha nem URL de conexão; com um nome `artigo2md-e2e-<aleatório>` gerado pelo teste, a guarda autoriza. Nenhuma chamada `down --volumes` ocorre sem projeto explícito.

### Registro da execução (operador, condição de fechamento, dec-037)

Uma execução verde do cenário 1.1 com `ARTIGO2MD_STACK=1` na máquina do operador fecha a feature (FR-029). Registre: data ____ · versão do macOS ____ · commit ____ · N de PDFs ____ · resultado ____ .

## 2. Roteiro manual de aceitação (US1, FR-008)

Executado pelo operador no app aberto, com Docker pronto e a pasta do repositório configurada. Registre o resultado observado em cada linha; o registro é do operador e não bloqueia o fechamento da feature (dec-037), que depende da execução verde do teste ponta a ponta (seção 1).

| # | Passo | Resultado esperado | Resultado observado |
|---|-------|--------------------|---------------------|
| M1 | Abrir **Infraestrutura** pela faixa de ícones e acionar **Iniciar infraestrutura** | os serviços aparecem em execução na aba de serviços (`desktop/README.md`, "Infraestrutura") | |
| M2 | Acionar **Iniciar workers** | o painel mostra o pool em execução (`docs/specs/desktop-stack-control/spec.md`, US3 cenário 1) | |
| M3 | Abrir **Projetos** e criar um projeto pela tela | o projeto aparece na lista (`docs/specs/desktop-projects/`) | |
| M4 | Adicionar uma pasta com PDFs ao projeto | os documentos aparecem como não processados | |
| M5 | Acionar **Processar** | os documentos passam por pendente/em execução até concluídos, com mais de um em execução ao mesmo tempo | |
| M6 | Abrir o histórico de um documento | tentativa, motor e resultado aparecem | |
| M7 | Abrir o resultado de um documento no visualizador | o Markdown aparece renderizado (títulos, tabelas, fórmulas quando houver), sem conteúdo vazio | |
| M8 | Acionar **Parar workers** e fechar o app | o pool para; a stack fica no ar, como definido na `desktop-stack-control` (block-002 daquela spec) | |

Data da execução, versão do macOS e commit do app: ____________________

## 3. `.dmg` (US2)

### Cenário 3.1 — Gerar e verificar (happy path)

1. `cd desktop` → 2. `npm ci` → 3. `npm run build:dmg` **(novo)**.
**Observado (onda-009)**: sem permissão de automação do Finder o passo do `bundle_dmg.sh` expira (-1712) e o build reprova; com `CI=true npm run build:dmg` passa, e o caminho é `desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/dmg/artigo2md_0.1.0_aarch64.dmg` (`research.md`, "Resultados observados").
**Expected**: código 0; saída com o caminho do `.dmg`, a SHA-256 e o commit; a verificação de assinatura do app de dentro do `.dmg` passou; o volume tem só o app e o destino para arrastá-lo: o script reprova se houver entrada visível além deles, ou qualquer entrada (visível ou oculta) cujo nome aponte para `stack`, código do worker ou ambiente Python; entradas ocultas do bundler são listadas na saída e, depois do primeiro build real (H-9), registradas e toleradas só as observadas.

### Cenário 3.2 — Instalar com quarentena (manual, FR-011, SC-004)

1. Copiar o `.dmg` para um segundo Mac Apple Silicon que nunca teve o app (dec-038; ou baixá-lo de verdade) → 2. conferir a quarentena com `xattr -l` → 3. abrir o `.dmg` e arrastar o app → 4. seguir só as instruções do `README.md` → 5. indicar a pasta do repositório em **Configurações > Pasta do repositório** → 6. iniciar infraestrutura e workers.
**Expected**: o app abre pelo caminho do Gatekeeper documentado e a stack e o pool sobem. O operador registra os nomes de botões e a ordem das telas observados, com a versão do macOS, e a documentação passa a citar só o observado. Enquanto o operador não registrar, a documentação marca os passos do Gatekeeper do `.dmg` como pendentes (FR-021); a SHA-256 é conferida antes de contornar o aviso.

### Cenário 3.3 — Conferir a integridade

1. `shasum -a 256 <arquivo>.dmg`.
**Expected**: o valor bate com o publicado na documentação junto do commit de origem.

### Cenário 3.4 — Máquina sem requisito (erro)

1. Rodar `npm run build:dmg` numa máquina sem `hdiutil` no `PATH` ou que não seja Apple Silicon.
**Expected**: código diferente de 0 e mensagem em português dizendo o requisito; nenhum `.dmg` gerado.

### Cenário 3.5 — `.dmg` antigo presente

1. Com um `.dmg` de build anterior em `bundle/dmg/` do alvo `aarch64-apple-darwin`, rodar `npm run build:dmg`.
**Expected**: o script remove os `.dmg` desse diretório antes do build e exige exatamente um `.dmg` novo; a SHA-256 impressa é a do arquivo novo (conferida com `shasum -a 256 <arquivo>.dmg`), nunca a do antigo.

### Cenário 3.6 — Assinatura quebrada (erro, SC-003)

1. Copiar um `.app` para uma pasta temporária e alterar um arquivo de `Contents/` → 2. chamar a função de verificação de assinatura do script (isolável, sem refazer o build) sobre essa cópia.
**Expected**: código diferente de 0, mensagem em português, e nenhum caminho nem SHA-256 de `.dmg` impressos.

## 4. CI (US3)

### Cenário 4.1 — PR verde

1. Abrir o PR da feature.
**Expected**: os jobs `pytest (ubuntu-latest)`, `pytest (macos-latest)` e `desktop` rodam; no `desktop`, `cargo test` roda antes de `npm test`; os testes opt-in aparecem como ignorados/pulados.

### Cenário 4.2 — Falha proposital (erro)

1. Num commit temporário, quebrar um teste do desktop → 2. empurrar.
**Expected**: o job `desktop` reprova com o nome do teste visível; reverter e conferir que volta a passar.

## 5. `serve` obsoleto (US5)

### Cenário 5.1

1. `uv run artigo2md serve --port <porta livre>`.
**Expected**: a saída de erro mostra o aviso de legado (texto de research R10); a saída padrão e a interface web ficam como antes; `uv run pytest` verde, incluindo o teste novo do aviso.

## 6. Conferência de comandos e caminhos (FR-021, SC-006)

Registro da evidência: cada comando ou caminho citado em `README.md`, `CLAUDE.md` e `desktop/README.md` ganha uma linha; o que não puder ser verificado fica como pendente, nunca como afirmação. Linhas acrescentadas pelas tarefas 3.2 e 8.5.

| Documento | Trecho | Comando ou caminho | Como foi conferido | Resultado | Pendente |
|-----------|--------|--------------------|--------------------|-----------|----------|
| `src/artigo2md/cli.py` (R10) | aviso de legado do `serve` | `uv run artigo2md serve --port 8791 --data-dir <pasta temporária>` | executado em segundo plano em 2026-12-01 (onda-008), `stdout` e `stderr` capturados à parte; processo encerrado ao final | `stderr`: aviso de legado exato de R10; `stdout`: `artigo2md 0.1.0 — interface em http://localhost:8791`; interface respondeu `HTTP/1.1 200 OK` com HTML | a seção "App desktop" do `README.md`, citada no aviso, ainda não existe (tarefa 8.1) |
| `README.md`, seção "App desktop" | `shasum -a 256 <arquivo>.dmg` | `shasum` é do macOS; `shasum -a 256` já executado no build (saída do script) e conferido contra o arquivo em 2026-12-01 | ok | — |
| `README.md`, seção "App desktop" | `npm ci`; `cargo test --locked` (em `desktop/src-tauri`) e `npm test` (em `desktop/`), nessa ordem | executados em 2026-12-01 (onda-009): `cargo test --locked` 556+14+2+2 testes ok, 1 ignorado; `npm test` 27 arquivos / 515 testes ok | ok | — |
| `README.md`, seção "App desktop" | `ARTIGO2MD_STACK=1 cargo test --test e2e_flow -- --ignored` | sem a variável, `--ignored` imprime a mensagem em português e termina; teste existe e compila. Com Docker não foi executado (tarefa 9.1, do operador) | ok sem a variável | execução com a stack real (9.1) |
| `README.md`, seção "App desktop"; `desktop/README.md` | `npm run build:dmg` e caminho `desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/dmg/artigo2md_<versão>_aarch64.dmg` | executado (`CI=true`) em 2026-12-01; caminho impresso pelo Tauri e pelo script; script `build:dmg` existe em `desktop/package.json` | ok (sem `CI=true`, o passo do Finder expirou: documentado) | — |
| `README.md`; `CLAUDE.md`; `desktop/README.md` | caminhos `desktop/`, `desktop/src-tauri/`, `desktop/src/`, `stack/` (`compose.yaml`, `up.sh`, `down.sh`), `src/artigo2md/api/`, `src/artigo2md/store/`, `docs/briefing.md`, `docs/constitution.md`, `docs/specs/`, `desktop/README.md`, `desktop/scripts/build-dmg.sh`, `desktop/src-tauri/tests/e2e_flow.rs`, `tests/make_e2e_pdfs.py` | teste de existência (`[ -e <caminho> ]`) em 2026-12-01 | todos existem | — |
| `CLAUDE.md`, instalação passos 6 e 7 | `npm run tauri dev`; `npm run build:dmg`; `uv run artigo2md serve --open` | scripts `tauri` e `build:dmg` conferidos em `desktop/package.json`; `serve` coberto pelo teste de 3.2 (tabela acima) | ok | — |
| `CLAUDE.md`, "Regras do projeto" | princípios I, II e IV da constitution 1.2.0 | texto lido em `docs/constitution.md` (loopback, licenças permissivas, testes do desktop antes do commit) | ok | — |
| `README.md`, `CLAUDE.md` | "Configurações > Pasta do repositório" e "Preparar modelos" | `desktop/src/lib/messages.ts` (`sectionRepo`, `prepareModels`) | ok | — |
| `desktop/README.md`, "Integridade do `.dmg` e publicação" | `gh release create <tag> <dmg> --title --notes-file --target [--draft]`; `gh release download <tag> --pattern --dir` | conferidos contra `gh release create --help` e `gh release download --help` (flags existem) | ok (ajuda); a release não foi criada (dec-036: manual do operador) | publicação real (9.4) |
| `README.md`; `desktop/README.md` | passos do Gatekeeper para o `.dmg` baixado (nomes de botões e ordem de telas) | não observado | — | **pendente** (9.3, segundo Mac) |
| `desktop/README.md` | busca de "esqueleto" e "Não há … `.dmg`" nos três documentos | `grep -n esqueleto README.md CLAUDE.md desktop/README.md` e busca de "nem `.dmg`"/"Não há … .dmg" | 0 ocorrências | — |

## 7. Registro das execuções do operador (dec-037, dec-038)

Preenchido pelo operador nas tarefas 9.1 a 9.5; vazio até lá.

| Tarefa | Data | Commit | Resultado | Observações |
|--------|------|--------|-----------|-------------|
| 9.1 teste ponta a ponta (`ARTIGO2MD_STACK=1`) | 2026-12-01 (15:44:04Z a 15:44:34Z) | `1f4e1ed` + alterações não commitadas da feature (worktree `desktop-release`) | verde: `test full_flow_from_stack_to_markdown ... ok`; `test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 14 filtered out; finished in 29.81s` | Executado pelo Claude Code a pedido do operador (block-004). Comando: `ARTIGO2MD_STACK=1 cargo test --locked --test e2e_flow -- --ignored --nocapture` em `desktop/src-tauri`. macOS 27.2.1 arm64, Docker 29.9.2. As seis etapas saíram `ok`, com a linha final `fluxo completo: seis etapas ok; limpeza e dados reais conferidos`. Depois do teste, os containers reais `artigo2md-api-1`, `artigo2md-postgres-1` e `artigo2md-rabbitmq-1` continuavam `Up 37 hours (healthy)`, os volumes `artigo2md_pgdata` e `artigo2md_rabbitmqdata` existiam e não sobrou recurso `artigo2md-e2e-*`. |
| 9.2 roteiro M1-M8 | | | | |
| 9.3 Gatekeeper no segundo Mac | | | | |
| 9.4 release no GitHub | | | | |
| 9.5 PR e CI (jobs `pytest` e `desktop`, falha proposital) | 2026-12-02 (job `desktop` das 00:34:47Z às 00:37:21Z) | `2d7338d` (merge do PR #32) | ok: jobs `pytest (ubuntu-latest)`, `pytest (macos-latest)` e `desktop (macos-15)` verdes na run 46703039986; no `desktop`, `npm ci`, depois `cargo test --locked` e depois `npm test`. Falha proposital (cenário 4.2) no PR #43 em 2026-12-07: a run 47745721507 reprovou o job `desktop` com `project_model::tests::purposeful_ci_failure_scenario_4_2 ... FAILED` no log e no check do PR; após o revert, a run 47746243502 voltou a passar | No PR #32 (run 46693284747) o job `desktop` foi cancelado na fila por falta de runner macOS arm64, sem executar passos; a primeira execução real foi no push do merge. Runner: imagem `macos-15-arm64` `20261123.0558.1`, Node.js 22.23.5 e NPM 10.9.9 segundo o README da imagem (o log não imprime as versões). Duração do job: 154 s nessa execução; de 137 s a 224 s nas 19 execuções verdes até 2026-12-06. Conferido pelo Claude Code com `gh run view` em 2026-12-06; detalhes em `research.md`, "Resultados observados (CI, 2026-12-06)". PR #43 fechado sem merge. Na hora do teste, o `main` não tinha proteção de branch e o check vermelho não bloqueava o merge. Desde 2026-12-07, `desktop (macos-15)` é check obrigatório no `main` (`enforce_admins: false`, então administradores podem contornar); ver `research.md`. |

## 8. Classificação das specs que citam `serve` (FR-026, tarefa 8.4)

Busca em 2026-12-01: `grep -rlE "\bserve\b" docs` (fora de `desktop-release`) listou 34 arquivos. Critério do FR-026: "contraditória" descreve `serve` ou a interface web como caminho atual recomendado sem ressalva. Resultado: nenhuma é contraditória; só as duas specs nomeadas recebem a nota de obsolescência (tarefa 8.4.1). `docs/briefing.md` e `docs/roadmap.md` são listados e não editados (dec-039; o roadmap não contradiz: a linha 9 trata do fechamento da versão desktop).

| Documento(s) | O que diz sobre `serve` | Classe | Remissão |
|--------------|-------------------------|--------|----------|
| `web-interface/spec.md` | descreve a interface web | alvo da nota (FR-026) | nota de obsolescência |
| `command-line-interface/spec.md` | descreve o subcomando `serve` | alvo da nota (FR-026) | nota de obsolescência |
| `web-interface/plan.md`, `web-interface/research.md`, `command-line-interface/{plan,research,tasks,quickstart,contracts/cli,checklists/requirements}.md` | histórico das duas features acima | histórico | não (cobertos pela nota da spec) |
| `conversion-queue/{spec,plan,research,tasks}.md`, `conversion-queue/contracts/worker-cli.md` | exigem `convert`/`doctor`/`serve` inalterados e sem importar a fila | histórico, sem contradição | não |
| `job-store/{spec,plan,research,tasks,checklists/performance}.md` | idem, para a camada de persistência | histórico, sem contradição | não |
| `desktop-stack-control/{spec,plan,research,tasks,quickstart,contracts/models-cli}.md` | idem, para o subcomando `models` | histórico, sem contradição | não |
| `container-stack/research.md`, `project-api/contracts/http-api.md`, `desktop-projects/spec.md`, `desktop-processing/tasks.md` | uso do verbo "servir" no sentido comum, sem relação com o subcomando | sem relação | não |
| `desktop-shell/{research,tasks}.md` | `command === "serve"` do Vite, sem relação com o subcomando | sem relação | não |
| `briefing.md` | lista `serve` e adia o destino do legado | listado, não editado (dec-039) | não |
| `roadmap.md` | item 9 (`desktop-release`) | listado, sem contradição | não |

