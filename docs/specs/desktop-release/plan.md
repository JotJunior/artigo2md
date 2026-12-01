# Implementation Plan: Fechamento da versão desktop

**Feature**: `desktop-release` | **Date**: 2026-12-01 | **Spec**: [spec.md](./spec.md)

> **Regra de veracidade (Constitution V)**: cada fato cita a fonte em [research.md](./research.md). Hipóteses não observadas aparecem como **H-n** e viram tarefas de validação no `execute-task`, nunca como fato.
>
> **Revisão block-003 (2026-12-01)**: o `.dmg` contém só o `.app`; repositório clonado, `uv` e Docker continuam pré-requisitos documentados, e continua valendo o FR-016 da `desktop-stack-control`. As decisões do ambiente embutido (research R1 a R7, dec-015 a dec-019) estão descartadas e ficam só como registro histórico.

## Summary

Fechar a versão desktop em cinco frentes, sem mudar o comportamento das features anteriores:

1. **Teste ponta a ponta opt-in** (US1): teste de integração Rust novo que usa o ciclo de vida do próprio app (`lifecycle::start_stack`, `PoolManager`) e as operações do núcleo (`ApiClient`, `read_project_markdown_with`) sobre uma cópia isolada da stack, percorre as seis etapas e confere o histórico no Postgres da stack do teste (R13). Mais o roteiro manual das etapas de janela (`quickstart.md`).
2. **`.dmg` só com o `.app`** (US2): comando `npm run build:dmg` que gera `.app` e `.dmg` pelo bundler do Tauri já instalado, verifica a assinatura ad hoc do app de dentro do `.dmg`, confere que o volume só tem o app e o destino, e imprime SHA-256 e commit de origem (R11, R12).
3. **CI do desktop** (US3): job `desktop` novo em `.github/workflows/tests.yml`, em `macos-15`, com `npm ci`, `cargo test --locked` e `npm test` nessa ordem, sem action nova (R14).
4. **Documentação** (US4): seção "App desktop" no `README.md`, `CLAUDE.md` alinhado à constitution 1.2.0 e `desktop/README.md` sem "esqueleto" e com o `.dmg` (R15).
5. **`serve` obsoleto** (US5): aviso em `sys.stderr` com o texto de R10 (dec-020), notas de obsolescência nas specs `web-interface` e `command-line-interface` e registro da decisão do operador.

## Technical Context

**Language/Version**: Python ≥ 3.10, CI em 3.12 (`pyproject.toml`; `.github/workflows/tests.yml`); Rust edition 2021, `rust-version = "1.90"`, testado com 1.100.0 (`desktop/src-tauri/Cargo.toml`; `desktop/README.md:22`); TypeScript/Svelte com Node `^20.19.0 || >=22.12.0` (`desktop/README.md:23`).
**Primary Dependencies**: já existentes — Tauri `=2.12.7`, `@tauri-apps/cli` 2.12.6, `reqwest` `=0.13.5`, vitest 5.1.1 (`Cargo.toml`, `desktop/package.json`); FastAPI/Docling/pika do projeto Python. **Nenhuma dependência nova** (R15).
**Storage**: Postgres e RabbitMQ da `stack/` (sem mudança de schema); o teste só lê o banco do seu próprio projeto de compose.
**Testing**: `uv run pytest` (raiz); `cargo test` e `npm test` em `desktop/`; teste novo `e2e_flow.rs` opt-in por `ARTIGO2MD_STACK=1` e `--ignored`.
**Target Platform**: macOS Apple Silicon (fonte: `docs/briefing.md:11`, "versão desktop, exclusiva para Apple por enquanto"; `aarch64-apple-darwin`, `minimumSystemVersion: "11.0"`, `tauri.conf.json`); CI em runners GitHub (`ubuntu-latest`/`macos-latest` para `pytest`, `macos-15` para o desktop).
**Project Type**: app desktop (Tauri) + CLI/API Python + stack de containers local; esta feature acrescenta teste, empacotamento, CI e documentação.
**Performance Goals**: N/A (nenhuma meta definida pelo operador; não se supõe uma).
**Constraints**: 100% local (Constitution I); nada de identidade de desenvolvedor nem notarização (spec, FR-010); o teste ponta a ponta não baixa imagens nem modelos (SC-008); a saída padrão de `serve` não muda (FR-023).
**Scale/Scope**: um job de CI novo, um teste Rust novo, um script de build novo, um script auxiliar de PDFs, uma linha de aviso no `cli.py`, quatro documentos e duas notas de obsolescência.

## Constitution Check

*GATE: verificado antes do Phase 0 (onda-004, com conflito em II que levou ao block-003) e re-verificado após o Phase 1 nesta onda.*

| Princípio | Status | Notas |
|-----------|--------|-------|
| I. Processamento 100% local | PASS | O teste usa portas em `127.0.0.1` (`stack/compose.yaml:5,17,36,81`), `HF_HUB_OFFLINE=1` no worker (`exec.rs:55-58`) e não baixa imagens nem modelos (R13, decisão 3). O `.dmg` não acrescenta download nem telemetria. O CI não roda a stack. Os testes do desktop não exigem Docker, stack, modelos nem serviço externo durante a execução; a instalação de dependências travadas (`npm ci`, crates) é permitida e fica fora do critério (FR-016, SC-008; tarefa 1.3). |
| II. Licença permissiva | PASS | Sem dependência nova de pip, npm ou cargo e sem action nova no CI (R14, R15). Ferramentas do `.dmg` (`codesign`, `hdiutil`, `shasum`) são do macOS e só rodam na máquina de build; o `bundle_dmg.sh` vem no `@tauri-apps/cli` já usado (Apache-2.0/MIT). O conflito LGPL/GPL do ambiente embutido (R1) deixou de existir com a opção C do block-003. |
| III. Mensagens em português | PASS | Erros do `build:dmg`, mensagens de etapa do teste ponta a ponta e o aviso do `serve` são em português (R10, R11, R13). |
| IV. Testes antes do commit | PASS | FR-029 exige `uv run pytest`, `cargo test` e `npm test` verdes; o teste com stack real fica atrás de `ARTIGO2MD_STACK=1`, como a constitution pede, e uma execução verde dele na máquina do operador é condição de fechamento (dec-037); o roteiro manual M1-M8 não bloqueia o fechamento; a conferência de Gatekeeper é num segundo Mac Apple Silicon (dec-038) (tarefa 1.7). |
| V. Veracidade de dados | PASS | Rotas, campos, colunas e comandos citados vêm do repositório ou de documentação oficial (research.md); nome do `.dmg`, comportamento do atalho de destino, isolamento por `name:` e versões do runner `macos-latest` estão como hipóteses (H-6, H-8 a H-18). |

**Re-check pós-design**: o design não cria serviço, camada nem dependência nova; o único diretório novo é `desktop/scripts/` (script do `.dmg`), justificado em R11. Nenhuma violação; Complexity Tracking vazio.

## Project Structure

### Documentation (this feature)

```text
docs/specs/desktop-release/
├── spec.md              # Clarified (block-001, block-002, block-003)
├── research.md          # Phase 0 (R1-R7 históricos; R8-R15)
├── plan.md              # este arquivo
├── quickstart.md        # roteiro E2E automatizado + roteiro manual da US1 + roteiro do .dmg
└── contracts/
    └── build-dmg.md     # contrato do comando npm run build:dmg [PROPOSTA]
```

`data-model.md`: **N/A** — a feature não cria entidade persistente nem altera schema; o teste só lê as tabelas existentes (`src/artigo2md/store/migrations/0001_initial.sql`).

### Source Code (repository root)

Caminhos existentes conferidos nesta onda; os marcados **(novo)** serão criados no `execute-task`.

```text
.github/workflows/tests.yml          # + job "desktop" (macos-15)
README.md                            # + seção "App desktop"; interface web como legado
CLAUDE.md                            # mapa do código, roteiro de instalação, regras alinhadas à constitution 1.2.0
src/artigo2md/cli.py                 # aviso de legado em cmd_serve (stderr)
tests/
├── test_cli.py                      # + teste do aviso (presença, idioma, stderr)
├── conftest.py                      # _article reutilizado pelo gerador de PDFs
└── make_e2e_pdfs.py                 # (novo) gera os PDFs do teste ponta a ponta
desktop/
├── README.md                        # título, .dmg, Gatekeeper, SHA-256, pré-requisitos
├── package.json                     # + script build:dmg
├── scripts/
│   └── build-dmg.sh                 # (novo) checagens, verificação do .dmg, SHA-256, commit
└── src-tauri/
    ├── tauri.conf.json              # sem mudança em bundle.targets (continua ["app"])
    └── tests/
        └── e2e_flow.rs              # (novo) teste ponta a ponta opt-in
docs/specs/web-interface/spec.md            # + nota de obsolescência
docs/specs/command-line-interface/spec.md   # + nota de obsolescência
```

**Structure Decision**: o teste ponta a ponta fica junto dos testes de integração Rust existentes (`api_roundtrip.rs`, `processing_roundtrip.rs`) porque só ali o núcleo do app é chamado diretamente (R13). O script do `.dmg` fica em `desktop/scripts/` para ser legível e testável fora do `package.json` (R11). Nenhuma mudança em `desktop/src-tauri/src/`: o app continua usando a pasta do repositório (FR-016 da `desktop-stack-control`).

## Convenções de Borda

**N/A — esta feature não cria nem altera borda.** O teste ponta a ponta atravessa bordas existentes (núcleo Rust ↔ API ↔ Postgres) e usa as convenções já declaradas: payloads e rotas em `docs/specs/project-api/contracts/http-api.md` e `live-events.md`, colunas em `src/artigo2md/store/migrations/0001_initial.sql`, tipos do app em `desktop/src/lib/types.ts` (comparados com `contract-samples.json` por `desktop/tests/contract.test.ts`). O próprio teste é o roundtrip real exigido para features com borda: ele compara o que a API devolve com o que está gravado no banco e no disco.

## Design por user story

### US1 — Teste ponta a ponta (FR-001 a FR-008)

Desenho completo em research R13. Pontos de implementação:

- `desktop/src-tauri/tests/e2e_flow.rs`: `#[ignore = …]` com motivo; guarda de `ARTIGO2MD_STACK=1`; pasta temporária com cópia isolada da stack (cópia dos arquivos do checkout, alterada só no `name:` próprio e no `.env` próprio com portas livres e credenciais aleatórias; `up.sh`, `down.sh` e o código do app não mudam; o ambiente do worker vem do checkout, FR-002); `DockerEnv` apontando para a cópia; `PoolManager` com 2 workers apontando para o checkout real e para a pasta de dados temporária.
- Etapas nomeadas com mensagem "Etapa N (<nome>) falhou: … Confira: …" em português (SC-001).
- Pré-condições sem rede: imagens presentes e modelos presentes (`check_models`); faltando, falha cedo com orientação (SC-008).
- Paralelismo por `job_state` no fluxo de eventos e por sobreposição de `started_at`/`finished_at` (FR-003).
- Histórico por `psql` no container do projeto do teste comparado com `document_result`/`document_history` (FR-004).
- Markdown por `read_project_markdown_with`, comparado byte a byte com `<data_dir>/<markdown_path>` (FR-005).
- Guarda de limpeza que roda em pânico e confere ausência de containers, volumes e workers do teste (FR-006, SC-002). Interrupção externa (`Ctrl-C`, `kill`) pode deixar resíduos: a execução seguinte os detecta e remove no início, só os do padrão `artigo2md-e2e-*` que passem pela guarda de nome (tarefa 2.3). "Dados reais intactos" (tarefa 2.4): comparar antes e depois os containers e volumes do projeto real, o `git status --porcelain` do checkout e a pasta de dados real (caminho lido da configuração do app).
- `tests/make_e2e_pdfs.py`: gera N PDFs válidos com `_article` (N é a constante única do script; com 2 workers, N ≥ 3, mais um arquivo inválido de propósito; tarefa 1.4). Risco: PDFs curtos podem não se sobrepor no tempo; contingência: aumentar o conteúdo gerado, a avaliar na tarefa 5.5.
- Roteiro manual: `quickstart.md`, seção "Roteiro manual de aceitação (US1)".

### US2 — `.dmg` (FR-009 a FR-013)

Desenho em R11 e R12; contrato em [contracts/build-dmg.md](./contracts/build-dmg.md).

- `npm run build:dmg` → `desktop/scripts/build-dmg.sh`: checagens com erro em português; `tauri build --bundles app,dmg --target aarch64-apple-darwin`; `verify:app`; montar o `.dmg` só para leitura, verificar a assinatura do app de dentro dele e conferir que o volume só tem o app e o destino (SC-009); desmontar; imprimir caminho, SHA-256 e commit.
- Documentação: instalação pelo `.dmg`, pré-requisitos (repositório clonado, `uv`, Docker com `docker compose`), Gatekeeper só com passos observados pelo operador, SHA-256 e commit de origem, aviso de build não reprodutível entre pastas.

### US3 — CI (FR-014 a FR-017)

Desenho em R14: job `desktop` em `macos-15`, `timeout-minutes: 30`, `actions/checkout@v7.0.1`, `npm ci` → `cargo test --locked` → `npm test`; job `pytest` sem mudança; testes opt-in aparecem como ignorados/pulados.

### US4 — Documentação (FR-018 a FR-021)

Desenho em R15. Todo comando citado é executado ou conferido; o que não for verificável fica como pendente (FR-021).

### US5 — `serve` obsoleto (FR-022 a FR-027)

- `src/artigo2md/cli.py`, `cmd_serve`: imprimir em `sys.stderr` o texto exato de R10 antes de subir a interface; nada mais muda (opções, código de saída, sondagem de porta, endereço impresso). Posição fixada (tarefa 1.1.3): depois da sondagem de porta e antes de `uvicorn.run`, logo após o `print` do endereço, para o caminho "porta em uso" (código 1, `test_serve_port_in_use_exits_with_suggestion`) permanecer idêntico.
- `tests/test_cli.py`: teste novo do aviso (presença do texto, português, saída de erro, saída padrão inalterada); sem perda de cobertura nos testes existentes de `serve` e `web`; única alteração: a asserção `err == ""` de `test_serve_does_not_warn_for_local_hosts` (`tests/test_cli.py:559`) passa a afirmar a ausência do aviso de exposição à rede ("não tem senha", "outras máquinas da rede") e a presença do aviso de legado (tarefa 1.1.1).
- `README.md:49` deixa de marcar a interface web como "(recomendado)"; passo 6 do roteiro do `CLAUDE.md` passa ao app desktop.
- Notas de obsolescência datadas (2026-12-01) nas specs `web-interface` e `command-line-interface`, com remissão a esta feature.
- Registro da decisão (FR-027): já está na própria spec (US5, "Decisão do operador", e "Clarifications"), com a opção, a data, a autoria, a justificativa conforme registrada e as opções não escolhidas. O `execute-task` só confere que os cinco itens continuam lá; nenhum arquivo novo.

## Segurança (gate owasp-security, onda-005)

Revisão do desenho (OWASP Top 10:2025, CI/CD Top 10). Nenhum achado crítico ou alto; os médios foram corrigidos no próprio desenho:

| Id | Severidade | Achado | Medida no desenho |
|----|-----------|--------|-------------------|
| S-1 | Média (A08, perda de dados) | Se o isolamento por `name:` falhar (H-15), o `down --volumes` da limpeza apagaria os volumes reais `pgdata`/`rabbitmqdata` do projeto `artigo2md` | A limpeza só roda `down --volumes` depois de conferir que o projeto alvo é o nome gerado pelo teste (`artigo2md-e2e-<aleatório>`, obtido por um só meio: o nome do projeto lido dos rótulos dos containers do próprio projeto de compose; o comando exato é provado na tarefa 5.3 e conferido em H-15); se o nome for `artigo2md` ou não puder ser conferido, o teste para sem apagar nada e diz isso em português. Sem `down --volumes` sem `-p`/projeto explícito: nenhuma chamada `down --volumes` ocorre sem projeto explícito (tarefa 2.5.3), e a guarda é uma função testável sem Docker (cenário 1.7 do quickstart). |
| S-2 | Média (CICD-SEC-3/-8) | Actions referenciadas por tag (`actions/checkout@v7.0.1`), não por SHA | O job novo herda `permissions: contents: read` do topo do workflow, não usa segredo nem `pull_request_target` (sem PPE com credenciais). Fixar `actions/checkout` pelo SHA do commit da tag `v7.0.1` no job novo, com a tag em comentário; o SHA não é escrito de memória: a leitura direta no repositório oficial foi negada pela guarda de rede (dec-044) e o operador forneceu o SHA `3d3c42e5aac5ba805825da76410c181273ba90b1` (fonte: fornecido pelo operador, dec-045), aplicado no job `desktop`. |
| S-3 | Média (A04/CWE-798) | Credenciais aleatórias do teste ponta a ponta gravadas em arquivo e possíveis de vazar em mensagens de falha | `.env` da cópia com permissão 0600 em pasta temporária própria (como `tests/test_stack_integration.py:206-215`); senha guardada no tipo `stack::secret::Secret` (já existente) e nunca impressa nas mensagens de etapa; pasta apagada na limpeza. Requisito verificável: nenhuma mensagem de etapa, log nem saída contém a senha nem a URL de conexão; teste unitário da formatação de falha injeta uma senha conhecida e afirma que ela não aparece (tarefa 2.6). |
| S-4 | Baixa (A08) | SHA-256 publicada no mesmo canal do `.dmg` detecta corrupção, mas não prova autoria (assinatura ad hoc não identifica o autor) | A documentação diz isso de forma explícita e recomenda conferir a soma e o commit pelo repositório do projeto, não só pela página de download. |
| S-5 | Baixa (CWE-78) | Script de shell do `.dmg` | `set -eu`, variáveis entre aspas, nenhum `eval`, caminhos montados a partir do diretório do script; `trap` desmonta o volume em qualquer saída; montagem só leitura e `-nobrowse`. |
| S-6 | Info (CICD-SEC-3) | `npm ci` executa scripts de instalação de dependências npm no runner | Lockfile travado (`package-lock.json`); runner sem segredo; nada novo em relação ao uso local já documentado. |

## Hipóteses a validar no execute-task

| Id | Hipótese | Como validar | Se falhar |
|----|----------|--------------|-----------|
| H-6 | Caminho e nome do `.dmg` em `…/bundle/dmg/` | primeiro build | documentar o valor observado |
| H-8 | App de dentro do `.dmg` passa em `codesign --verify --deep --strict` | passo (d) do `build:dmg` | build reprova; investigar; nunca relaxar FR-010 |
| H-9 | Volume tem o atalho de destino | listar o volume montado | configurar `bundle.macOS.dmg.applicationFolderPosition` ou registrar |
| H-10 | Passo do Finder roda sem interação | primeiro build | registrar o pedido observado na documentação |
| H-11 | Quarentena do `.dmg` passa ao app copiado | `xattr -l` | ajustar o roteiro do Gatekeeper ao observado |
| H-12 | `npm ci` com o npm do Node 22.23.5 aceita o lockfile | primeira execução do job | usar o Node 24 em cache na imagem e registrar |
| H-13 | `cargo test` no runner sem Docker nem rede além dos crates | primeira execução do job | ajustar e registrar |
| H-14 | Teste quebrado de propósito reprova o PR | PR da feature | corrigir o job |
| H-15 | `name:` na cópia isola containers, volumes e rede | `docker compose ls`, `docker volume ls` | passar `COMPOSE_PROJECT_NAME` por outro meio sem tocar o app, ou bloqueio humano |
| H-16 | Worker com `--project <checkout>` não suja o checkout | `git status` após o teste | ajustar o teste |
| H-17 | 2 workers cabem na RAM com o padrão | execução do teste | `--min-free-memory 0`, como o teste existente |
| H-18 | `engine: "auto"` converte offline com os modelos presentes | execução do teste | orientar "Preparar modelos" |

## Complexity Tracking

Sem violações de constitution a justificar.
