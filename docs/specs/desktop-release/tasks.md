# Tarefas artigo2md - Fechamento da versão desktop (desktop-release)

Escopo: backlog da feature `desktop-release` (spec revisada pelo block-003: `.dmg` só com o `.app`), derivado de `spec.md`, `plan.md`, `research.md`, `quickstart.md`, `contracts/build-dmg.md` e dos checklists `requirements.md` e `security.md`. Cobre: resolução dos requisitos em conflito/ambíguos e dos gaps dos checklists (FASE 1 e 2), `serve` obsoleto, job de CI do desktop, teste ponta a ponta opt-in, `build:dmg`, validação das hipóteses H-n, documentação, tarefas manuais de aceitação do operador e fechamento. Decisões humanas em vigor: block-002/dec-009 (`serve` obsoleto), block-003/dec-022 (`.dmg` só com o `.app`), dec-036 (publicação manual por release do GitHub), dec-037 (E2E verde com `ARTIGO2MD_STACK=1` fecha a feature; roteiro M1-M8 não bloqueia), dec-038 (conferência do Gatekeeper em segundo Mac), dec-039 (briefing fora do escopo).

**Legenda de status:**
- `[ ]` Pendente
- `[~]` Em andamento
- `[x]` Concluido
- `[!]` Bloqueado

**Legenda de criticidade:**
- `[C]` Critico - Impacto financeiro direto ou bloqueante
- `[A]` Alto - Funcionalidade essencial
- `[M]` Medio - Necessario mas sem urgencia imediata

**Convenções deste backlog:**
- Tarefas marcadas "(manual - operador)" dependem do operador (Docker real, segundo Mac, GitHub); o agente não as executa nem as marca como concluídas por relato.
- `cargo` fica em `~/.cargo/bin` (fora do `PATH`): use `PATH="$HOME/.cargo/bin:$PATH"` ou o caminho completo.
- Nada de commit, push ou PR sem pedido do operador. Mensagens ao usuário em português; sintaxe (nomes de arquivos, funções, variáveis) em inglês.
- Tarefas de requisito (FASE 1 e 2) editam `spec.md`, `plan.md`, `research.md`, `quickstart.md` e `contracts/build-dmg.md`; cada edição cita a tarefa de origem.

---

## FASE 1 - Requisitos: conflitos e ambiguidades

### 1.1 Resolver o conflito do aviso do `serve` com o teste existente (CHK019) `[A]`

Ref: checklists/requirements.md CHK019; spec FR-023, FR-024, Edge Cases (aviso do `serve`); plan US5; `tests/test_cli.py:555-559`

- [x] 1.1.1 Registrar a resolução no FR-024 e na borda "Aviso do `serve` e testes existentes": o aviso fica em `stderr` (FR-023, consentido no block-002); a única alteração em teste existente é a asserção `err == ""` de `test_serve_does_not_warn_for_local_hosts` (a única do arquivo, linha 559), que passa a afirmar a ausência do aviso de exposição à rede ("não tem senha", "outras máquinas da rede") e a presença do aviso de legado; hosts locais continuam sem aviso de rede, preservando a intenção do teste (FR-015 do `command-line-interface`), sem perda de cobertura
- [x] 1.1.2 Ajustar o `plan.md` (US5, item `tests/test_cli.py`) onde diz "testes existentes de `serve` sem alteração" para "sem perda de cobertura; única alteração: a asserção descrita em 1.1.1"
- [x] 1.1.3 Fixar no `plan.md` a posição do aviso em `cmd_serve`: depois da sondagem de porta e antes de `uvicorn.run`, para o caminho "porta em uso" (código 1, `test_serve_port_in_use_exits_with_suggestion`) permanecer idêntico
- [x] 1.1.4 Confirmar por busca que nenhum outro teste de `serve`/`web` afirma `err == ""` e anotar o resultado (insumo da tarefa 3.1)
- [x] 1.1.5 Marcar CHK019 em `checklists/requirements.md` citando esta tarefa

### 1.2 Alinhar FR-002 à cópia isolada da stack (CHK018) `[A]`

Ref: checklists/requirements.md CHK018; spec FR-002; research R13.2; plan US1

- [x] 1.2.1 Reescrever o FR-002: os arquivos da stack do teste são uma cópia dos arquivos do checkout, alterada apenas no `name:` do compose e no `stack/.env`; o ambiente do worker (`uv run --no-sync --project`) vem do próprio checkout, indicado explicitamente no teste
- [x] 1.2.2 Registrar no FR-002 que `up.sh`, `down.sh` e o código do app não mudam; só arquivos da cópia mudam (R13.2)
- [x] 1.2.3 Alinhar o cenário 1 da US1 e o item "Isolamento" do `plan.md` à nova redação
- [x] 1.2.4 Marcar CHK018 no checklist citando esta tarefa

### 1.3 Separar execução de instalação em FR-016 e tornar SC-008 verificável (CHK011, CHK012) `[A]`

Ref: checklists/requirements.md CHK011, CHK012; spec FR-016, SC-008, FR-028; research R13.3, R14 (H-13); contracts/build-dmg.md §Invariantes

- [x] 1.3.1 Reescrever o FR-016: os testes do desktop MUST NOT exigir Docker, stack no ar, modelos de conversão nem chamar serviço externo durante a execução; a instalação de dependências travadas (`npm ci`, crates do `Cargo.lock`) é permitida e fica fora do critério
- [x] 1.3.2 Reescrever o SC-008 com critérios observáveis, sem medição de tráfego de rede: portas da stack do teste em `127.0.0.1` (`stack/compose.yaml:5,17,36,81`), worker com `HF_HUB_OFFLINE=1` (`exec.rs:55-58`), teste sem pull de imagem nem download de modelo (pré-condições falham cedo), PDFs gerados localmente
- [x] 1.3.3 Alinhar o Constitution Check I do `plan.md` e os Invariantes do contrato `build:dmg` à nova redação
- [x] 1.3.4 Marcar CHK011 e CHK012 no checklist citando esta tarefa

### 1.4 Quantificar os PDFs do teste ponta a ponta (CHK002) `[A]`

Ref: checklists/requirements.md CHK002; spec FR-003, FR-001; research R13.4, R13.6; plan US1

- [x] 1.4.1 Fixar em R13.4 e no `plan.md`: com 2 workers, observar sobreposição exige no mínimo 3 PDFs válidos (mais de o número de workers) mais 1 inválido de propósito; o valor exato N é uma constante única em `tests/make_e2e_pdfs.py` e fica registrada no quickstart (cenário 1.1)
- [x] 1.4.2 Refletir no FR-003, no cenário 2 da US1 e no quickstart 1.1 que "mais de um job em andamento" pressupõe N válidos maior que o número de workers
- [x] 1.4.3 Registrar no `plan.md` o risco de PDFs curtos não se sobreporem no tempo e a contingência (aumentar o conteúdo gerado), a avaliar na tarefa 5.5
- [x] 1.4.4 Marcar CHK002 no checklist citando esta tarefa

### 1.5 Definir commit de origem, SHA-256 e canal de publicação (CHK004; dec-036) `[A]`

Ref: checklists/requirements.md CHK003 (respondido, dec-036), CHK004; spec FR-012, US2 cenário 4, Edge Cases, Key Entities; contracts/build-dmg.md §Sequência 5

- [x] 1.5.1 Fixar a definição de "commit de origem": saída de `git rev-parse HEAD` impressa pelo `build:dmg` no momento do build (com aviso quando há mudança não commitada); o commit que contém a documentação é posterior e diferente, e isso é dito no texto
- [x] 1.5.2 Reescrever o FR-012 conforme dec-036: a publicação é manual, por release do GitHub feita pelo operador, com o `.dmg` anexado e a SHA-256 e o commit de origem nas notas da release; a documentação traz o passo a passo, o comando de conferência (`shasum -a 256 <arquivo>.dmg`), a remissão às notas da release e o aviso de build não reprodutível; a SHA de um build específico não é gravada no repositório
- [x] 1.5.3 Ajustar o cenário 4 da US2, a borda "Versão do app diferente da do repositório clonado" e Key Entities (Pacote `.dmg`) à nova redação
- [x] 1.5.4 Registrar em "Fora de escopo" da spec: workflow de release e automação de publicação (dec-036)
- [x] 1.5.5 Marcar CHK004 no checklist citando esta tarefa

### 1.6 Unificar o critério do conteúdo do volume do `.dmg` (CHK021) `[M]`

Ref: checklists/requirements.md CHK021; spec FR-013, SC-009; contracts/build-dmg.md §Sequência 4; research R11 (H-9)

- [x] 1.6.1 Unificar a redação do contrato (passo 4) e do SC-009: a raiz do volume tem só o app e o destino de arrastar; entradas ocultas criadas pelo bundler são listadas na saída do build, registradas depois do primeiro build real (H-9) e toleradas só as observadas
- [x] 1.6.2 Definir a regra testável: o script reprova se houver entrada visível além do app e do destino, ou qualquer entrada (visível ou oculta) cujo nome aponte para `stack`, código do worker ou ambiente Python; os padrões de nome exatos são proposta e entram no contrato como tal
- [x] 1.6.3 Refletir a regra no cenário 3.1 do quickstart
- [x] 1.6.4 Marcar CHK021 no checklist citando esta tarefa

### 1.7 Alinhar FR-008, FR-029 e SC-004 às decisões do operador (dec-037, dec-038) `[A]`

Ref: checklists/requirements.md CHK032, CHK033 (respondidos); spec FR-008, FR-029, FR-011, SC-004, US2 Independent Test; plan Constitution Check IV

- [x] 1.7.1 FR-029: acrescentar, como condição de fechamento, uma execução verde do teste ponta a ponta com `ARTIGO2MD_STACK=1` na máquina do operador (dec-037), registrada no quickstart; manter `uv run pytest`, `cargo test` e `npm test`
- [x] 1.7.2 FR-008: o roteiro M1-M8 fica documentado e a execução dele é registrada pelo operador sem bloquear o fechamento (dec-037); remover a exigência de registro "antes de a feature ser dada como concluída", hoje em conflito com dec-037
- [x] 1.7.3 SC-004, US2 Independent Test e FR-011: a conferência de quarentena e Gatekeeper é feita num segundo Mac Apple Silicon que nunca teve o app (dec-038), como tarefa manual de aceitação; enquanto não registrada, a documentação marca os passos do Gatekeeper como pendentes (FR-021)
- [x] 1.7.4 Alinhar o Constitution Check IV do `plan.md` e as notas dos cenários 3.2 e da seção 2 do quickstart
- [x] 1.7.5 Marcar a resolução no checklist (itens CHK032, CHK033 já respondidos) citando esta tarefa

### 1.8 Fixar rótulos, status e escopo de FR-018, FR-026 e do cabeçalho da spec (CHK014, CHK023, CHK029) `[M]`

Ref: checklists/requirements.md CHK014, CHK023, CHK029; spec FR-018, FR-023, FR-026, cabeçalho "Status"; research R10

- [x] 1.8.1 FR-018: fixar o título da seção do `README.md` como "App desktop" (o texto do aviso do `serve`, R10, remete a esse título)
- [x] 1.8.2 Atualizar o cabeçalho "Status" da spec para refletir o pipeline (plano, checklists e backlog existentes)
- [x] 1.8.3 FR-026: delimitar o escopo: nota de obsolescência obrigatória nas duas specs nomeadas; as demais specs que citam `serve` (busca registrada, pelo menos 18 arquivos) são classificadas como histórico sem contradição ou contraditória; só as contraditórias (que descrevem `serve` como caminho atual recomendado sem ressalva) recebem remissão de uma linha à esta feature
- [x] 1.8.4 Definir "contraditória" no FR-026 e registrar que `docs/roadmap.md` e `docs/briefing.md` são listados mas não editados, exceto remissão no roadmap se contradisser (dec-039 mantém o briefing fora)
- [x] 1.8.5 Marcar CHK014, CHK023 e CHK029 no checklist citando esta tarefa

### 1.9 Registrar as respostas do operador aos itens {humano} (dec-036 a dec-039) `[M]`

Ref: checklists/requirements.md CHK003, CHK032, CHK033, CHK034

- [x] 1.9.1 Marcar CHK003 (dec-036), CHK032 (dec-037), CHK033 (dec-038) e CHK034 (dec-039) em `checklists/requirements.md`, citando a Decisão
- [x] 1.9.2 Refletir no backlog: 1.5 (dec-036), 1.7 e 9.1 a 9.3 (dec-037, dec-038), 9.4 (dec-036) e Escopo Excluído (dec-036, dec-039)
- [x] 1.9.3 Atualizar as notas de `checklists/requirements.md` com o novo estado dos itens {humano}

---

## FASE 2 - Requisitos: gaps dos checklists

### 2.1 Definir a seleção do `.dmg` gerado agora (CHK005) `[A]`

Ref: checklists/requirements.md CHK005; contracts/build-dmg.md §Sequência 4-5, §Saída; research R11 (H-6)

- [x] 2.1.1 Escrever no contrato: antes de `tauri build`, o script remove os `.dmg` do diretório `bundle/dmg/` do alvo `aarch64-apple-darwin` (artefato de build, não versionado) e, depois, exige exatamente um `.dmg` novo; sem ele o build reprova em português
- [x] 2.1.2 Escrever o mesmo critério em §Saída ("o arquivo montado, verificado e somado é o gerado nesta execução")
- [x] 2.1.3 Acrescentar cenário 3.5 ao quickstart: com um `.dmg` antigo presente, a SHA-256 impressa é a do novo
- [x] 2.1.4 Marcar CHK005 no checklist citando esta tarefa

### 2.2 Cenário negativo de assinatura quebrada (CHK006; security CHK017) `[C]`

Ref: checklists/requirements.md CHK006; checklists/security.md CHK017; spec SC-003, FR-010; contracts/build-dmg.md §Sequência 3-4

- [x] 2.2.1 Acrescentar cenário 3.6 ao quickstart: assinatura inválida num `.app` temporário (cópia com um arquivo de `Contents/` alterado) faz a verificação do script retornar código diferente de 0, sem imprimir caminho nem SHA-256 de `.dmg`
- [x] 2.2.2 Registrar no contrato que a verificação de assinatura é uma função isolável do script, para ser exercitada sem refazer o build completo
- [x] 2.2.3 Refletir no SC-003 que o critério "100% dos casos" é exercitado por esse cenário
- [x] 2.2.4 Marcar CHK006 (requirements) e CHK017 (security) citando esta tarefa

### 2.3 Resíduos de execução interrompida por sinal (CHK009; security CHK004) `[A]`

Ref: checklists/requirements.md CHK009; checklists/security.md CHK004; spec FR-006, SC-002; research R13.9

- [x] 2.3.1 Escrever em R13.9, FR-006 e SC-002: o guarda cobre pânico; interrupção externa (`Ctrl-C`, `kill`) pode deixar projeto `artigo2md-e2e-*`, volumes e pasta temporária; a execução seguinte detecta e remove esses resíduos no início, só os que casam com o padrão gerado pelo teste e passam pela guarda de nome (2.5)
- [x] 2.3.2 Acrescentar cenário 1.6 ao quickstart: interromper o teste durante o processamento e rodar de novo; resíduos são reportados e removidos antes da etapa 1
- [x] 2.3.3 Documentar no quickstart a limpeza manual equivalente para o operador, sem comando que dependa de nome real do projeto do app
- [x] 2.3.4 Marcar CHK009 (requirements) e CHK004 (security) citando esta tarefa

### 2.4 Método de verificação de "dados reais intactos" (CHK010) `[A]`

Ref: checklists/requirements.md CHK010; spec SC-002, FR-006; research R13.9 (H-16)

- [x] 2.4.1 Definir o método em R13.9 e SC-002: antes e depois do teste, comparar (a) containers e volumes do projeto real `artigo2md` (nomes e ids não mudam), (b) `git status --porcelain` do checkout (H-16) e (c) a listagem da pasta de dados real da pessoa quando existir, cujo caminho é lido da configuração do app e não suposto
- [x] 2.4.2 Definir a verificação de que a pasta temporária do teste foi removida
- [x] 2.4.3 Refletir no "Expected" do quickstart 1.1
- [x] 2.4.4 Marcar CHK010 no checklist citando esta tarefa

### 2.5 Guarda de nome do projeto antes de `down --volumes` (security CHK002; S-1) `[C]`

Ref: checklists/security.md CHK002; plan §Segurança S-1; research R13.9 (H-15)

- [x] 2.5.1 Escolher método único para conferir o projeto alvo e gravá-lo no `plan.md` (S-1): a comparação exata do nome do projeto contra o gerado `artigo2md-e2e-<aleatório>`, obtido por um só meio (rótulos dos containers ou `docker compose ls`, o escolhido é provado na tarefa 5.3 e conferido em H-15); sem conferência possível, o teste para sem apagar nada
- [x] 2.5.2 Acrescentar cenário 1.7 ao quickstart: a guarda recusa a limpeza quando o nome é `artigo2md` (teste da função sem Docker) e diz isso em português
- [x] 2.5.3 Registrar que nenhuma chamada `down --volumes` ocorre sem projeto explícito
- [x] 2.5.4 Marcar CHK002 do `security.md` citando esta tarefa

### 2.6 Ausência de segredo em mensagens, logs e saída (security CHK006; S-3) `[C]`

Ref: checklists/security.md CHK006; plan §Segurança S-3; spec FR-007; `desktop/src-tauri/src/stack/secret.rs`

- [x] 2.6.1 Acrescentar requisito verificável em R13.5/FR-007: nenhuma mensagem de etapa, log nem saída do teste contém a senha ou a URL de conexão da stack do teste
- [x] 2.6.2 Definir o critério de aceite: teste unitário da formatação de falha injeta uma senha conhecida e afirma que ela não aparece; cenários 1.4, 1.5 e 1.7 conferem a ausência
- [x] 2.6.3 Marcar CHK006 do `security.md` citando esta tarefa

### 2.7 Registro da conferência de comandos e caminhos (CHK028) `[M]`

Ref: checklists/requirements.md CHK028; spec FR-021, SC-006

- [x] 2.7.1 Criar a seção "6. Conferência de comandos e caminhos (FR-021, SC-006)" no `quickstart.md`, com tabela: documento, trecho, comando ou caminho, como foi conferido, resultado, pendente
- [x] 2.7.2 Referenciar a seção no FR-021 como o local do registro de evidência
- [x] 2.7.3 Marcar CHK028 no checklist citando esta tarefa

### 2.8 SHA-256 prova integridade, não autoria (security CHK015; S-4) `[M]`

Ref: checklists/security.md CHK015; plan §Segurança S-4; spec FR-012, US2 cenário 4

- [x] 2.8.1 Acrescentar ao FR-012: a SHA-256 prova integridade e não autoria (a assinatura ad hoc não identifica o autor); orientar conferir a soma e o commit também pelo repositório do projeto, não só pela página de download
- [x] 2.8.2 Refletir no cenário 4 da US2
- [x] 2.8.3 Marcar CHK015 do `security.md` citando esta tarefa

### 2.9 Ordem da verificação no Gatekeeper e proibição de recomendação global (security CHK016) `[M]`

Ref: checklists/security.md CHK016; spec FR-011, US2 cenários 3-4; research R12

- [x] 2.9.1 Acrescentar ao FR-011: a documentação MUST mandar conferir a SHA-256 antes de contornar o aviso do Gatekeeper e MUST NOT recomendar desabilitar o Gatekeeper globalmente
- [x] 2.9.2 Refletir no cenário 3 da US2
- [x] 2.9.3 Marcar CHK016 do `security.md` citando esta tarefa e fechar as demais pendências do `security.md` com a referência às tarefas (CHK002, 004, 006, 015, 016, 017)

---

## FASE 3 - `serve` obsoleto (US5)

### 3.1 Aviso de legado em `cmd_serve` com teste (FR-022 a FR-024) `[A]`

Ref: spec FR-022, FR-023, FR-024, SC-007; research R10; tarefa 1.1; `src/artigo2md/cli.py` (`cmd_serve`)

- [x] 3.1.1 RED: escrever em `tests/test_cli.py` o teste novo do aviso: texto exato de R10 em `stderr` (hosts locais e `--host 0.0.0.0`, com `--open` e `--port`), em português, ausente da saída padrão
- [x] 3.1.2 Ajustar `test_serve_does_not_warn_for_local_hosts` conforme 1.1.1 (ausência do aviso de rede, não de `stderr` vazio)
- [x] 3.1.3 GREEN: imprimir o texto de R10 em `sys.stderr` em `cmd_serve`, depois da sondagem de porta e antes de `uvicorn.run`
- [x] 3.1.4 Rodar `uv run pytest tests/test_cli.py tests/test_web.py` e depois `uv run pytest` completo, verdes
- [x] 3.1.5 Conferir que `src/artigo2md/web.py`, `src/artigo2md/static/index.html` e `tests/test_web.py` não têm diff, e que o diff de `cmd_serve` só acrescenta o aviso (opções, código de saída, sondagem e endereço inalterados)

### 3.2 Verificação manual do `serve` (cenário 5.1) `[M]`

Ref: quickstart §5; spec US5 cenário 1

- [x] 3.2.1 Rodar `uv run artigo2md serve --port <porta livre>` em segundo plano e capturar `stderr` e `stdout` separadamente
- [x] 3.2.2 Conferir o aviso em `stderr`, o endereço impresso em `stdout` e a interface respondendo; encerrar o processo ao final
- [x] 3.2.3 Registrar o resultado na tabela da seção 6 do quickstart

---

## FASE 4 - CI do desktop (US3)

### 4.1 Job `desktop` em `.github/workflows/tests.yml` (FR-014 a FR-017) `[A]`

Ref: spec FR-014, FR-015, FR-016, FR-017, SC-005; research R14; plan §Segurança S-2, S-6; tarefa 1.3

- [x] 4.1.1 Ler o SHA do commit da tag `v7.0.1` de `actions/checkout` no repositório oficial (por exemplo, `gh api` sobre a tag, desreferenciando tag anotada) e registrar a fonte; nunca escrever o SHA de memória (S-2). Resolvida pelo operador (dec-045): o SHA `3d3c42e5aac5ba805825da76410c181273ba90b1` foi fornecido pelo operador como o commit da tag `v7.0.1` (a leitura direta foi negada pela guarda de rede, dec-044); fonte registrada: "fornecido pelo operador, dec-045"
- [x] 4.1.2 Acrescentar o job `desktop`: `runs-on: macos-15`, `timeout-minutes: 30`, `actions/checkout` fixado por SHA com a tag em comentário, passos `npm ci` (em `desktop`), `cargo test --locked` (em `desktop/src-tauri`) e `npm test` (em `desktop`), nessa ordem; sem action nova, sem segredo, sem `pull_request_target` Feito: job `desktop` em `.github/workflows/tests.yml` (checkout fixado por SHA com `# v7.0.1`).
- [x] 4.1.3 Conferir por diff que o job `pytest` e as permissões (`contents: read`) permanecem idênticos Feito: `git diff` do workflow só tem linhas acrescentadas (nenhuma removida); `permissions: contents: read` e o job `pytest` intactos.
- [x] 4.1.4 Validar a sintaxe do YAML com ferramenta já disponível na máquina, sem instalar nada novo Feito: `ruby -ryaml` carregou o arquivo (jobs `pytest`, `desktop`; passos na ordem `npm ci`, `cargo test --locked`, `npm test`).
- [x] 4.1.5 Ensaio local da mesma ordem (`cargo test --locked`, depois `npm test`), conferindo que `e2e_flow` e os demais testes opt-in aparecem como ignorados/pulados e que não há chamada a Docker nem a modelos Feito: `cargo test --locked` (556 + 2 + 2 testes, 0 falhas) e `npm test` (27 arquivos, 515 testes) verdes; sem Docker nem modelos.

---

## FASE 5 - Teste ponta a ponta (US1)

### 5.1 Gerador de PDFs do teste (`tests/make_e2e_pdfs.py`) `[A]`

Ref: spec FR-001; research R13.4; tarefa 1.4; `tests/conftest.py` (`_article`)

- [x] 5.1.1 RED: teste do gerador (pytest, em `tmp_path`): gera N PDFs válidos (N conforme 1.4, constante única) que abrem com `pypdfium2` e 1 arquivo inválido de propósito
- [x] 5.1.2 Implementar `tests/make_e2e_pdfs.py` reutilizando `_article` de `tests/conftest.py`, com a pasta de saída como argumento e os caminhos gerados impressos
- [x] 5.1.3 Rodar o gerador por `uv run --no-sync --project <repo> python tests/make_e2e_pdfs.py <pasta>` (a forma que o teste Rust usará) e conferir os arquivos
- [x] 5.1.4 Rodar `uv run pytest` sobre o teste novo e a suíte, verdes

### 5.2 Esqueleto do teste opt-in, etapas e pré-condições (FR-007, SC-001) `[A]`

Ref: spec FR-007, SC-001; research R13.3, R13.5, R13.10; quickstart 1.3 a 1.5

- [x] 5.2.1 Criar `desktop/src-tauri/tests/e2e_flow.rs` com `#[ignore = "usa Docker e a stack: rode com ARTIGO2MD_STACK=1 cargo test --test e2e_flow -- --ignored"]`; dentro, sem `ARTIGO2MD_STACK=1` termina na hora com mensagem em português, sem tocar Docker nem rede Feito em `desktop/src-tauri/tests/e2e_flow.rs`: `--ignored` sem a variável imprime a mensagem em português e termina (1 teste, 0,00 s).
- [x] 5.2.2 Implementar o invólucro de etapa com a mensagem "Etapa N (<nome>) falhou: <motivo>. Confira: <o que conferir>" e o teste unitário do formato Feito: `format_failure` + `step`; testes `failure_message_has_the_documented_shape` e `failure_message_never_contains_the_injected_password`.
- [x] 5.2.3 Implementar as pré-condições sem rede: Docker disponível, imagens presentes (`ImagesMissing` de `start_stack`) e modelos presentes (`check_models`), falhando cedo com orientação em português (cenários 1.4 e 1.5) Feito no corpo do teste (Docker pronto via `detect`, `uv`, modelos via `check_models`, imagens via `images::check`); a falha em campo é conferida na execução do operador (9.1).
- [x] 5.2.4 Rodar `cargo test` sem a variável e confirmar `e2e_flow` ignorado com o motivo (cenário 1.3) Feito: `cargo test --locked` mostra `full_flow_from_stack_to_markdown ... ignored, usa Docker e a stack: rode com ARTIGO2MD_STACK=1 ...`.

### 5.3 Isolamento, credenciais e guarda de limpeza (FR-006, S-1, S-3, SC-002) `[C]`

Ref: spec FR-006, SC-002; plan §Segurança S-1, S-3; research R13.2, R13.9; tarefas 2.3 a 2.6

- [x] 5.3.1 Montar a pasta temporária com a cópia isolada de `stack/` (`name:` `artigo2md-e2e-<aleatório>`), `.env` com permissão 0600, portas livres, credenciais aleatórias e `ARTIGO2MD_DATA_DIR` temporário; senha só no tipo `Secret` Feito em `build_sandbox`/`env_text`/`write_private` (cópia de `stack/`, `name:` trocado, `.env` 0600, portas livres, senha aleatória só em `Secret`); teste `generated_env_is_valid_private_and_has_random_credentials` valida com `EnvFile::validate` e confere 0600.
- [x] 5.3.2 Implementar a função de guarda do nome do projeto (método único de 2.5) com testes unitários sem Docker: recusa `artigo2md`, recusa nome não conferível, aceita o padrão gerado Feito: `project_guard`/`guard_by_labels` (método único: rótulo `com.docker.compose.project` dos containers e volumes; consulta que falha = recusa), testes `guard_refuses_the_real_project`, `guard_refuses_names_it_cannot_confirm`, `guard_accepts_the_generated_pattern`.
- [x] 5.3.3 Implementar o guarda de limpeza que roda também em pânico: `PoolManager::stop`, `stop_stack`, `down --volumes --remove-orphans` com projeto explícito e só após a guarda, remoção da pasta temporária e conferência final de que não restam containers, volumes nem workers do teste Feito: `Cleanup` (também em `Drop`/pânico): `PoolManager::stop`, `stop_stack`, `compose -p <nome> down --volumes --remove-orphans` só após a guarda, remoção da pasta e conferência de sobras. O comportamento com Docker real fica para 9.1.
- [x] 5.3.4 Implementar a detecção e remoção de resíduos de execução anterior interrompida (2.3), só do padrão gerado e após a guarda Feito: `remove_residues` (projetos `artigo2md-e2e-*` e pastas temporárias de mesmo padrão, após a guarda). Comportamento com Docker real fica para 9.1.
- [x] 5.3.5 Teste unitário de que mensagens de falha e saída não contêm a senha injetada (2.6) Feito: `failure_message_never_contains_the_injected_password`.
- [x] 5.3.6 Implementar a verificação de dados reais intactos antes/depois (2.4) e a conferência de `git status` do checkout (H-16) Feito: `real_snapshot`/`compare_snapshots` (containers, volumes do projeto real, `git status --porcelain`, pasta de dados lida da configuração do app); teste `real_data_snapshots_flag_any_change`.

### 5.4 Etapas 1 a 3: subir a stack, criar o projeto, adicionar a pasta (FR-001, FR-002) `[A]`

Ref: spec FR-001, FR-002; research R13.1, R13.2; `docs/specs/project-api/contracts/http-api.md`

- [x] 5.4.1 Etapa 1: `DockerEnv` sobre a cópia isolada, `lifecycle::start_stack` e `PoolManager` com 2 workers (`repo` = checkout, pasta de dados temporária; `--min-free-memory` conforme H-17) Feito na etapa 1 do teste (`DockerEnv` sobre a cópia, `start_stack`, `PoolManager` com 2 workers; `--min-free-memory` padrão do app ou `ARTIGO2MD_E2E_MIN_FREE_MEMORY_MB`).
- [x] 5.4.2 Etapas 2 e 3: `ApiClient::create_project`, `add_source` e `enqueue_project` usando só rotas e campos do contrato publicado Feito nas etapas 2 e 3 (`create_project`, `add_source`, `enqueue_project`).
- [x] 5.4.3 Gerar os PDFs pela forma de 5.1.3 e registrar a pasta como fonte do projeto Feito: gerador chamado por `uv run --no-sync --project <checkout> python tests/make_e2e_pdfs.py <pasta>`, pasta registrada como fonte `folder`/`in_place`.
- [x] 5.4.4 Teste de compilação e de unidades sem Docker (`cargo test`) verde; execução real fica para 9.1 Feito: `cargo test --locked` verde (556 + 14 + 2 + 2 testes, 1 ignorado); execução real fica para 9.1.

### 5.5 Etapa 4: processamento em paralelo (FR-003) `[A]`

Ref: spec FR-003; research R13.6; `docs/specs/project-api/contracts/live-events.md`; tarefa 1.4

- [x] 5.5.1 Ler o fluxo `GET /v1/projects/{id}/events` e contar jobs em `running` simultâneos; exigir mais de um Feito: fluxo `GET /v1/projects/{id}/events` lido com `FrameParser`; exige pico de jobs em `running` maior que 1.
- [x] 5.5.2 Segunda evidência: sobreposição de `started_at`/`finished_at` da tabela `jobs` Feito: consulta `jobs` (`started_at`/`finished_at` em epoch) via `psql` e `any_overlap`.
- [x] 5.5.3 Exigir todos os PDFs válidos em `succeeded` e o inválido em `failed`; definir e documentar o tempo máximo de espera da etapa Feito: válidos em `succeeded`, inválido em `failed`; tempo máximo da etapa 15 min (`PROCESSING_TIMEOUT`, documentado no cabeçalho do teste).
- [x] 5.5.4 Teste unitário da lógica de contagem de simultaneidade com eventos sintéticos Feito: `concurrency_counts_overlapping_running_jobs` e `interval_overlap_is_detected`.

### 5.6 Etapas 5 e 6: histórico no banco e Markdown no visualizador (FR-004, FR-005) `[A]`

Ref: spec FR-004, FR-005; research R13.7, R13.8; `src/artigo2md/store/migrations/0001_initial.sql`

- [x] 5.6.1 Etapa 5: consultar o Postgres do projeto do teste por `docker compose ... exec -T postgres psql` e comparar, por documento, tentativas (`job_attempts.engine`), resultado (`job_results.engine`, `markdown_path`) e eventos (`history_events`) com `document_result` e `document_history` da API Feito: `psql` em `job_attempts`, `job_results`, `history_events` comparado com `document_result`/`document_history`/`job_attempts` da API (`compare_*`).
- [x] 5.6.2 Confirmar que o PDF inválido tem `job_failed` no histórico e os demais terminam (cenário 1.2) Feito: `check_terminal_events` (inválido com `job_failed`, válidos com `job_succeeded`).
- [x] 5.6.3 Etapa 6: `read_project_markdown_with` devolve conteúdo não vazio e idêntico, byte a byte, ao arquivo em `<data_dir>/<markdown_path>` Feito: `read_project_markdown_with` não vazio e idêntico, byte a byte, ao arquivo em `<data_dir>/<markdown_path>`.
- [x] 5.6.4 Teste unitário das comparações com dados sintéticos, sem Docker Feito: `history_comparisons_use_synthetic_data`.

---

## FASE 6 - `.dmg` só com o `.app` (US2)

### 6.1 Script `desktop/scripts/build-dmg.sh` e `npm run build:dmg` (FR-009, FR-010, FR-013, SC-003, SC-009) `[A]`

Ref: contracts/build-dmg.md; spec FR-009, FR-010, FR-013, SC-003, SC-009; research R11; plan §Segurança S-5; tarefas 1.6, 2.1, 2.2

- [x] 6.1.1 RED: decidir onde ficam os testes do script, preferindo pytest em `tests/` (o gate declarado `uv run pytest` os cobre), com `skipif` fora de macOS para os que exigem `hdiutil`/`codesign`; escrever os casos: arquitetura diferente de `arm64`, ferramenta ausente, assinatura quebrada (2.2), seleção do `.dmg` novo (2.1) e regra do volume (1.6)
- [x] 6.1.2 Implementar as verificações de pré-requisito (arm64; `npm`, `cargo`, `codesign`, `hdiutil`, `shasum`, `git`) com erro em português dizendo o que falta e apontando `desktop/README.md`
- [x] 6.1.3 Implementar a sequência: limpar `.dmg` antigos (2.1), `tauri build --bundles app,dmg --target aarch64-apple-darwin`, `npm run verify:app`, montar com `hdiutil attach -readonly -nobrowse`, `codesign --verify --deep --strict --verbose=2` no app de dentro, regra do volume (1.6), desmontar sempre, imprimir caminho, SHA-256 e commit (com aviso de mudança não commitada)
- [x] 6.1.4 Aplicar a robustez de S-5: `set -eu`, variáveis entre aspas, nenhum `eval`, caminhos a partir do diretório do script, `trap` de desmontagem
- [x] 6.1.5 Acrescentar o script `build:dmg` ao `desktop/package.json` sem alterar `build:app` nem `verify:app`; `bundle.targets` continua `["app"]`
- [x] 6.1.6 Rodar os testes do script e `uv run pytest`, verdes

### 6.2 Build real do `.dmg` e observação dos valores (cenário 3.1) `[A]`

Ref: quickstart 3.1, 3.4, 3.5, 3.6; research R11 (H-6, H-8 a H-10)

- [x] 6.2.1 Rodar `npm ci` e `npm run build:dmg` com `~/.cargo/bin` no `PATH`, em Mac Apple Silicon Feito: `npm ci` e `npm run build:dmg`: sem `CI` o passo do Finder expirou (-1712, H-10); com `CI=true npm run build:dmg` exit 0.
- [x] 6.2.2 Registrar caminho, nome do arquivo, SHA-256, commit e a lista do conteúdo do volume (incluindo entradas ocultas) em `research.md`, seção "Resultados observados" Registrado em `research.md`, "Resultados observados".
- [x] 6.2.3 Exercitar os cenários 3.4 (sem requisito), 3.5 (`.dmg` antigo) e 3.6 (assinatura quebrada) e registrar o resultado Feito: 3.4 (sem `hdiutil`: erro em português, exit 1), 3.5 (`.dmg` antigo removido, SHA-256 do novo) e 3.6 (assinatura quebrada: erro, exit 1, sem SHA); detalhes em `research.md`.
- [x] 6.2.4 Conferir que nenhum artefato de build aparece como alteração versionada em `git status` Feito: `git status` sem artefato de build.

---

## FASE 7 - Validação das hipóteses H-n

### 7.1 H-6: caminho e nome do `.dmg` `[M]`

Ref: plan §Hipóteses H-6; research R11

- [x] 7.1.1 Observar o diretório e o nome do `.dmg` no primeiro build (6.2) Feito.
- [x] 7.1.2 Registrar o valor observado em `research.md`, "Resultados observados" Registrado em `research.md`, "Resultados observados".
- [x] 7.1.3 Atualizar contrato, quickstart e documentação com o valor observado (não o suposto) Feito no contrato (`contracts/build-dmg.md`), no quickstart 3.1 e em `desktop/README.md`.

### 7.2 H-8: o app dentro do `.dmg` passa em `codesign --verify --deep --strict` `[C]`

Ref: plan §Hipóteses H-8; spec FR-010; research R11

- [x] 7.2.1 Confirmar o resultado do passo de verificação do script sobre o app montado Feito: `valid on disk` / `satisfies its Designated Requirement` sobre o app montado.
- [x] 7.2.2 Registrar o resultado e a saída do `codesign` em `research.md` Registrado em `research.md`, "Resultados observados".
- [x] 7.2.3 Se falhar: o build reprova, investigar a causa, nunca relaxar a verificação (FR-010), e registrar bloqueio humano se a correção exigir identidade de desenvolvedor Não se aplicou: a condição não ocorreu (a verificação passou / o atalho existe / a quarentena passou).

### 7.3 H-9: o volume tem o atalho de destino `[M]`

Ref: plan §Hipóteses H-9; research R11; tarefa 1.6

- [x] 7.3.1 Listar o volume montado e confirmar o atalho para a pasta de aplicativos Feito: `Applications -> /Applications` presente.
- [x] 7.3.2 Registrar o conteúdo observado (incluindo ocultos) e fechar a lista de tolerância da tarefa 1.6 Feito: tolerada só `.VolumeIcon.icns`. Registrado em `research.md`, "Resultados observados".
- [x] 7.3.3 Se não houver o atalho: configurar `bundle.macOS.dmg.applicationFolderPosition` ou registrar a divergência no contrato Não se aplicou: a condição não ocorreu (a verificação passou / o atalho existe / a quarentena passou).

### 7.4 H-10: o passo do Finder roda sem interação `[M]`

Ref: plan §Hipóteses H-10; research R11

- [x] 7.4.1 Observar se o primeiro build pede permissão de automação ou abre janela Feito: sem interação o passo do Finder expirou (-1712).
- [x] 7.4.2 Registrar o pedido observado, com o texto, em `research.md` Registrado o erro observado; o texto do pedido do macOS não foi visto (sessão sem quem respondesse).
- [x] 7.4.3 Documentar o pedido em `desktop/README.md` (tarefa 8.3) se houver Feito em `desktop/README.md`.

### 7.5 H-11: a quarentena do `.dmg` passa ao app copiado `[M]`

Ref: plan §Hipóteses H-11; research R12; tarefa 9.3

- [x] 7.5.1 Aplicar o atributo de quarentena ao `.dmg` com `xattr -w com.apple.quarantine` (valor observado de um download real quando disponível), copiar o app do volume e conferir `xattr -l` Feito com valor sintético no formato de um download de navegador (não de um download real).
- [x] 7.5.2 Registrar o valor exato observado em `research.md` Registrado em `research.md`, "Resultados observados".
- [x] 7.5.3 Se não passar: ajustar o roteiro do Gatekeeper ao observado (tarefa 8.3) Não se aplicou: a condição não ocorreu (a verificação passou / o atalho existe / a quarentena passou).

### 7.6 H-12: `npm ci` com o npm do Node 22.23.5 aceita o lockfile (manual - operador: depende do PR) `[M]`

Ref: plan §Hipóteses H-12; research R14

- [x] 7.6.1 Conferir o resultado do passo `npm ci` na primeira execução do job `desktop` (requer PR aberto pelo operador, 9.5) Feito: no PR #32 o job foi cancelado na fila sem executar passos; a primeira execução real foi a run 46703039986 (push do merge, 2026-12-02), com `npm ci` verde (`added 105 packages ... in 3s`). Registro em `research.md`, "Resultados observados (CI, 2026-12-06)".
- [x] 7.6.2 Registrar a versão do Node e do npm do runner e o resultado em `research.md` Feito: Node.js 22.23.5 e NPM 10.9.9, lidos do README da imagem `macos-15-arm64` `20261123.0558.1` (o log não imprime as versões); H-12 confirmada em `research.md`, "Resultados observados (CI, 2026-12-06)".
- [x] 7.6.3 Se falhar: usar o Node 24 em cache na imagem, sem action nova se possível, e registrar a escolha Não se aplicou: `npm ci` passou.

### 7.7 H-13: `cargo test` no runner sem Docker nem rede além dos crates (manual - operador: depende do PR) `[M]`

Ref: plan §Hipóteses H-13; research R14; tarefa 1.3

- [x] 7.7.1 Conferir o resultado do passo `cargo test --locked` na primeira execução do job (9.5) Feito: verde na run 46703039986 (`556 passed; 0 failed` na biblioteca), antes de `npm test`.
- [x] 7.7.2 Registrar a duração observada para ajustar `timeout-minutes` (R14.3) e o resultado Feito: job de 154 s na primeira execução e de 137 s a 224 s nas 19 execuções verdes até 2026-12-06; `timeout-minutes: 30` mantido, redução a critério do operador. Registro em `research.md`, "Resultados observados (CI, 2026-12-06)".
- [x] 7.7.3 Se falhar: ajustar o job e registrar Não se aplicou: `cargo test --locked` passou.

### 7.8 H-14: teste quebrado de propósito reprova o PR (manual - operador: depende do PR) `[M]`

Ref: plan §Hipóteses H-14; spec SC-005; quickstart 4.2

- [x] 7.8.1 Executar o cenário 4.2 no PR da feature (9.5) Feito num PR temporário, já que o PR da feature (#32) estava mergeado: PR #43, fechado sem merge. A run 47745721507 reprovou o job `desktop`.
- [x] 7.8.2 Registrar o nome do teste visível no resultado do CI Feito: `test project_model::tests::purposeful_ci_failure_scenario_4_2 ... FAILED` no log do passo "Testes do Rust"; `gh pr checks 43` mostrou `desktop (macos-15) fail`. Registrado em `research.md`.
- [x] 7.8.3 Reverter a falha, confirmar que o job volta a passar e corrigir o job se não reprovou Feito: o revert `7203a41` deixou o código igual ao `main`, e o job `desktop` passou na run 47746243502. O job reprovou como esperado, então não precisou de correção. Na hora do teste, o `main` não tinha proteção de branch e o check vermelho não bloqueava o merge. Desde 2026-12-07, `desktop (macos-15)` é check obrigatório no `main`.

### 7.9 H-15: `name:` na cópia isola containers, volumes e rede `[C]`

Ref: plan §Hipóteses H-15, §Segurança S-1; research R13.2

- [x] 7.9.1 Durante uma execução real (9.1), conferir `docker compose ls` e `docker volume ls`: só o nome do teste aparece e a stack real, se no ar, não é tocada Feito por conferência equivalente, não literal: o teste compara containers e volumes do projeto real antes e depois (`compare_snapshots`) e consulta os recursos do projeto do teste pelo rótulo `com.docker.compose.project`; passou (`limpeza e dados reais conferidos`), e o command pai viu depois `artigo2md-api-1`, `artigo2md-postgres-1`, `artigo2md-rabbitmq-1` `Up (healthy)`, volumes `artigo2md_pgdata`/`artigo2md_rabbitmqdata` presentes e nenhum `artigo2md-e2e-*`. A saída de `docker compose ls` durante a execução não foi capturada (o teste dura 30 s e ninguém a rodou em paralelo).
- [x] 7.9.2 Registrar o resultado e o método escolhido em 2.5 em `research.md` Feito em `research.md`, "Resultados observados (E2E, onda-010)".
- [x] 7.9.3 Se falhar: passar `COMPOSE_PROJECT_NAME` por outro meio sem tocar o app, ou registrar bloqueio humano; nunca executar `down --volumes` sem a guarda Não se aplicou: a condição não ocorreu (o isolamento por `name:` funcionou).

### 7.10 H-16: o worker com `--project <checkout>` não suja o checkout `[M]`

Ref: plan §Hipóteses H-16; research R13

- [x] 7.10.1 Rodar `git status --porcelain` antes e depois de uma execução real (9.1) Feito pelo próprio teste (`RealSnapshot.git_status` antes e depois, `compare_snapshots`): sem diferença. O checkout tinha alterações não commitadas da feature, então a saída não é vazia; a comparação é de igualdade.
- [x] 7.10.2 Registrar o resultado em `research.md` Feito em `research.md`, "Resultados observados (E2E, onda-010)".
- [x] 7.10.3 Se sujar: ajustar o teste e registrar Não se aplicou: a condição não ocorreu.

### 7.11 H-17: 2 workers cabem na RAM com o padrão `[M]`

Ref: plan §Hipóteses H-17; research R13; `tests/test_desktop_stack_integration.py:92-99`

- [x] 7.11.1 Observar a execução real (9.1): a proteção de RAM recusa ou não os workers Feito: sem `ARTIGO2MD_E2E_MIN_FREE_MEMORY_MB` no comando registrado, o teste usou `DEFAULT_MIN_FREE_MEMORY_MB`; a etapa 4 (processar em paralelo) saiu `ok` com todos os jobs em estado terminal, então os workers não foram recusados. A memória livre medida na hora não foi registrada no log.
- [x] 7.11.2 Se recusar, usar `--min-free-memory 0` como o teste existente e registrar o motivo no teste e em `research.md` Não se aplicou: a condição não ocorreu.
- [x] 7.11.3 Registrar o resultado Feito em `research.md`, "Resultados observados (E2E, onda-010)". Vale para esta máquina e este momento, não como garantia geral.

### 7.12 H-18: `engine: "auto"` converte offline com os modelos presentes `[A]`

Ref: plan §Hipóteses H-18; research R13

- [x] 7.12.1 Observar na execução real (9.1) que os PDFs válidos terminam em `succeeded` sem rede, com `HF_HUB_OFFLINE=1` Feito: `pool.rs:387` define `HF_HUB_OFFLINE=1` no ambiente dos workers e o teste exige `succeeded` nos válidos e `failed` no de falha propositada (`job.status`, linha ~994); a etapa 4 e seu veredito saíram `ok`. Ressalva: a máquina tinha rede, então "sem rede" é garantido pela variável, não por desconexão.
- [x] 7.12.2 Registrar o motor escolhido e o resultado em `research.md` Feito: o teste passou a imprimir, na etapa 5, o motor de `job_results` e as tentativas de `job_attempts` em ordem (`e2e_flow.rs`). Nova execução em 2026-12-06 (`ARTIGO2MD_STACK=1 cargo test --locked --test e2e_flow -- --ignored --nocapture`, 1 passed em 28,72 s): documentos 1 a 4 com `docling`, uma tentativa cada. Registrado na linha H-18 de `research.md`.
- [x] 7.12.3 Se falhar: orientar "Preparar modelos" na mensagem de pré-condição e registrar Não se aplicou: a condição não ocorreu.

---

## FASE 8 - Documentação (US4 e US5)

### 8.1 Seção "App desktop" no `README.md` (FR-018, FR-025) `[A]`

Ref: spec FR-018, FR-025, US4; research R15; tarefas 1.5, 1.8, 2.8, 2.9

- [x] 8.1.1 Criar a seção "App desktop" após "Uso": o que é, pré-requisitos (repositório clonado em **Configurações > Pasta do repositório**, `uv`, Docker com `docker compose`, modelos pelo passo "Preparar modelos"), instalação pelo `.dmg`, abertura pelo Gatekeeper (só passos observados; o resto marcado pendente), como rodar os testes, como gerar o `.dmg` e link para `desktop/README.md` Feito em `README.md`, seção "App desktop".
- [x] 8.1.2 Trocar "(recomendado)" na linha da interface web por descrição como legado Feito.
- [x] 8.1.3 Conferir que o título "App desktop" existe e bate com o texto do aviso do `serve` Feito: o título é exatamente "App desktop" e o aviso do `serve` o cita.
- [x] 8.1.4 Registrar cada comando e caminho citado na tabela da seção 6 do quickstart Feito na seção 6 do `quickstart.md`.

### 8.2 `CLAUDE.md` alinhado ao produto e à constitution 1.2.0 (FR-019, FR-025) `[A]`

Ref: spec FR-019, FR-025; `docs/constitution.md` (versão 1.2.0, Sync Impact Report); research R15

- [x] 8.2.1 Acrescentar `desktop/`, `stack/`, `src/artigo2md/api/` e `src/artigo2md/store/` ao mapa do código, com base na leitura dos diretórios Feito em `CLAUDE.md` (mapa com `desktop/`, `stack/`, `docs/`, `api/`, `store/`).
- [x] 8.2.2 Cobrir o desktop em "Quando o usuário pedir para instalar" e trocar o passo 6 (`artigo2md serve --open`) pelo caminho do app desktop Feito: passos 6 e 7 da instalação.
- [x] 8.2.3 Alinhar "Regras do projeto" à constitution 1.2.0 lendo o texto dela (licenças permissivas além de MIT/Apache/BSD, serviços locais em loopback, testes do desktop antes de commit que o toca), sem remover `uv run pytest` antes do commit nem as regras de licença e de privacidade Feito, lendo `docs/constitution.md` 1.2.0 (princípios I, II e IV).
- [x] 8.2.4 Registrar os caminhos e comandos conferidos na seção 6 do quickstart Feito na seção 6.

### 8.3 `desktop/README.md`: título, `.dmg`, Gatekeeper, SHA-256 e publicação (FR-011, FR-012, FR-020) `[A]`

Ref: spec FR-011, FR-012, FR-013, FR-020; research R12, R15; tarefas 1.5, 2.8, 2.9, 7.1 a 7.5; dec-036

- [x] 8.3.1 Corrigir o título ("esqueleto") e a frase "Não há notarização nem `.dmg` nesta feature" Feito em `desktop/README.md`.
- [x] 8.3.2 Documentar `npm run build:dmg`, o caminho e o nome do `.dmg` observados (H-6) e os pré-requisitos antes do primeiro uso Feito: seção "Build do `.dmg`" (caminho observado, pré-requisitos, passo do Finder).
- [x] 8.3.3 Instruções de instalação e Gatekeeper: reutilizar o caminho já observado para o `.app`, acrescentar abrir o `.dmg` e arrastar o app, mandar conferir a SHA-256 antes de contornar o aviso, não recomendar desabilitar o Gatekeeper; nomes de botão novos só depois de 9.3, até lá marcados "pendente de observação" Feito; os nomes de botão do `.dmg` baixado ficam marcados "pendente de observação" (9.3).
- [x] 8.3.4 Documentar a integridade (comando `shasum -a 256`, SHA-256 e commit nas notas da release, integridade não é autoria, build não reprodutível entre pastas) Feito.
- [x] 8.3.5 Documentar o passo a passo da publicação manual por release do GitHub (dec-036), conferindo cada comando contra a ajuda da própria ferramenta antes de citá-lo Feito; `gh release create`/`gh release download` conferidos contra `--help` (flags `--title`, `--notes-file`, `--target`, `--draft`, `--pattern`, `--dir`).
- [x] 8.3.6 Registrar os comandos conferidos na seção 6 do quickstart Feito na seção 6.

### 8.4 Notas de obsolescência e registro da decisão do `serve` (FR-026, FR-027) `[M]`

Ref: spec FR-026, FR-027; tarefa 1.8

- [x] 8.4.1 Acrescentar nota datada (2026-12-01) com remissão a esta feature em `docs/specs/web-interface/spec.md` e `docs/specs/command-line-interface/spec.md`, sem apagar texto histórico Feito em `docs/specs/web-interface/spec.md` e `docs/specs/command-line-interface/spec.md`.
- [x] 8.4.2 Listar por busca as demais specs que citam `serve`, classificar cada uma (histórico ou contraditória) numa tabela no `quickstart.md`, e acrescentar remissão de uma linha só nas contraditórias Feito: seção 8 do `quickstart.md`; nenhuma spec contraditória, então nenhuma remissão extra.
- [x] 8.4.3 Conferir que a spec desta feature mantém os cinco itens do registro da decisão (opção, data, autoria, justificativa conforme registrada, opções não escolhidas) Conferido: spec tem a opção (marcar como obsoleto), a data 2026-12-01, a autoria (block-002), a justificativa conforme registrada e as opções não escolhidas (FR-027, linha da decisão do operador).

### 8.5 Conferência final dos comandos e caminhos citados (FR-021, SC-006) `[A]`

Ref: spec FR-021, SC-006; quickstart §6; tarefa 2.7

- [x] 8.5.1 Executar ou conferir contra o repositório cada comando e caminho da tabela da seção 6 e preencher resultado Feito: a tabela da seção 6 tem resultado preenchido; o que não foi executável (Docker, release, Gatekeeper) está na coluna Pendente.
- [x] 8.5.2 Buscar "esqueleto" e "Não há ... `.dmg`" nos três documentos: 0 ocorrências como afirmação atual Feito: 0 ocorrências de "esqueleto" e de "nem `.dmg`"/"Não há … `.dmg`" nos três documentos.
- [x] 8.5.3 Manter como "pendente" tudo que não pôde ser verificado (por exemplo, Gatekeeper no segundo Mac), nunca como afirmação Feito: Gatekeeper do `.dmg` baixado, execução do e2e com Docker e publicação da release ficam como pendentes.

---

## FASE 9 - Aceitação do operador (manual - operador)

### 9.1 Execução verde do teste ponta a ponta com `ARTIGO2MD_STACK=1` (manual - operador; condição de fechamento, dec-037) `[A]`

Ref: spec FR-029, SC-001, SC-002; quickstart 1.1; dec-037

- [x] 9.1.1 Conferir os pré-requisitos: Docker com `docker compose`, imagens da stack presentes, modelos preparados (`uv run artigo2md models status --json`) Feito pelas próprias pré-condições do teste (Docker via `detect`, `uv`, `check_models`, `images::check`), que passaram: a etapa 1 saiu `ok`. O comando `models status --json` não foi rodado à parte.
- [x] 9.1.2 Rodar em `desktop/src-tauri`: `ARTIGO2MD_STACK=1 "$HOME/.cargo/bin/cargo" test --test e2e_flow -- --ignored` e anexar a saída Feito em 2026-12-01 (15:44:04Z a 15:44:34Z) com `--locked --nocapture`: `test full_flow_from_stack_to_markdown ... ok`; `1 passed; 0 failed; 0 ignored; 14 filtered out; finished in 29.81s`. Evidência: `docs/specs/desktop-release/quickstart.md`, seção 7, linha 9.1; log bruto em `/private/tmp/claude-502/-Users-jot-Projects--lab-artigo2md-desktop-release/faae79f9-0cf2-4610-a036-8cd047afa61f/scratchpad/e2e-run.log`.
- [x] 9.1.3 Registrar data, commit e resultado das seis etapas na seção "7. Registro das execuções do operador" do `quickstart.md` Feito: linha 9.1 da seção 7 do `quickstart.md` (data, commit `1f4e1ed` + alterações não commitadas, seis etapas `ok`).
- [x] 9.1.4 Conferir depois da execução: nenhum container, volume ou worker do projeto do teste e checkout limpo (insumo das hipóteses 7.9 a 7.12) Feito: a linha final do teste (`limpeza e dados reais conferidos`) e a conferência do command pai registrada no `quickstart.md` mostram que não sobrou recurso `artigo2md-e2e-*` e que os containers/volumes reais seguem intactos. Ressalva: o checkout tem alterações não commitadas da feature, então o critério verificado é `git status --porcelain` igual antes e depois (`compare_snapshots`), não "limpo".

### 9.2 Roteiro manual M1-M8 (manual - operador; não bloqueia o fechamento, dec-037) `[M]`

Ref: spec FR-008; quickstart §2

- [ ] 9.2.1 Executar M1 a M8 no app aberto, com Docker pronto e a pasta do repositório configurada
- [ ] 9.2.2 Preencher "Resultado observado" de cada linha, com data, versão do macOS e commit do app
- [ ] 9.2.3 Registrar as divergências encontradas como pendências, sem alterar a spec

### 9.3 Conferência de quarentena e Gatekeeper em segundo Mac (manual - operador, dec-038) `[A]`

Ref: spec FR-011, SC-004; quickstart 3.2; research R12 (H-11); dec-038

- [ ] 9.3.1 Copiar o `.dmg` (ou baixá-lo de uma release) para um segundo Mac Apple Silicon que nunca teve o app e conferir a quarentena com `xattr -l`
- [ ] 9.3.2 Abrir o `.dmg`, arrastar o app, seguir só as instruções do `README.md`, indicar a pasta do repositório e iniciar infraestrutura e workers
- [ ] 9.3.3 Registrar nomes de botões, ordem das telas e versão do macOS observados, na seção 7 do quickstart
- [ ] 9.3.4 Atualizar o `desktop/README.md` e o `README.md` (8.1, 8.3) com o observado, removendo as marcas "pendente"

### 9.4 Publicar a release no GitHub (manual - operador, dec-036) `[M]`

Ref: spec FR-012; dec-036; tarefa 8.3

- [ ] 9.4.1 Gerar o `.dmg` final com `npm run build:dmg` a partir do commit a publicar
- [ ] 9.4.2 Criar a release no GitHub com o `.dmg` anexado e, nas notas, a SHA-256 e o commit de origem impressos pelo build, seguindo o passo a passo de 8.3.5
- [ ] 9.4.3 Baixar o `.dmg` publicado e conferir a SHA-256 contra as notas; registrar o resultado na seção 7 do quickstart

### 9.5 PR da feature: primeira execução do CI e falha proposital (manual - operador) `[M]`

Ref: spec SC-005; quickstart 4.1, 4.2; hipóteses H-12, H-13, H-14

- [x] 9.5.1 Abrir o PR da feature e conferir que os jobs `pytest` (ubuntu e macos) e `desktop` rodam, com `cargo test` antes de `npm test` Feito: no PR #32 (run 46693284747) os dois `pytest` passaram e o `desktop` foi cancelado na fila por falta de runner macOS arm64; os três jobs rodaram verdes na run 46703039986 (push do merge), com `cargo test --locked` antes de `npm test`. Registro na seção 7 do quickstart.
- [x] 9.5.2 Executar o cenário 4.2 (falha proposital num teste do desktop) e conferir a reprovação com o nome do teste visível; reverter e conferir que volta a passar Feito no PR #43 (runs 47745721507, reprovada, e 47746243502, verde após o revert), registrado em 7.8.
- [x] 9.5.3 Registrar a duração do job, as versões de Node e npm do runner e os resultados na seção 7 do quickstart, alimentando as tarefas 7.6 a 7.8 Feito: duração, versões, o resultado da run verde e o da falha proposital estão na linha 9.5 da seção 7 do quickstart.

---

## FASE 10 - Fechamento

### 10.1 Gate de testes completo (FR-029, Constitution IV) `[C]`

Ref: spec FR-029; `docs/constitution.md` Princípio IV; gate declarado `uv run pytest`

- [x] 10.1.1 Rodar `uv run pytest` na raiz, verde Feito na onda-010: `gate-verify.sh run` (gate=pass, exit 0, wave=onda-010) e `uv run pytest -q`: `1682 passed, 96 skipped, 8 warnings in 62.08s`.
- [x] 10.1.2 Rodar `cargo test --locked` em `desktop/src-tauri` (com `~/.cargo/bin` no `PATH`) e depois `npm test` em `desktop`, nessa ordem, verdes Feito na onda-010: `cargo test --locked`: 556 + 0 + 2 + 14 (1 ignorado, o E2E com Docker) + 2 testes, 0 falhas; `npm test`: `Test Files 27 passed (27)`, `Tests 515 passed (515)`.
- [x] 10.1.3 Confirmar que `git status` só mostra arquivos da feature (nenhum artefato de build, nenhum segredo) e que nada foi commitado sem pedido Feito: `git status --porcelain` lista só arquivos de código/documentação da feature, mais `.claude/` (estado do orquestrador) e `.mcp.json` (descritor do servidor de estado, criado pelo ambiente, não pela feature; não deve ir num commit sem revisão). HEAD segue em `1f4e1ed`: nada foi commitado.

### 10.2 Critérios de fechamento e consistência final `[A]`

Ref: spec FR-029, SC-001 a SC-009; dec-037; checklists

- [x] 10.2.1 Conferir que os itens {auto} dos dois checklists estão marcados ou têm tarefa/registro citado Feito: `security.md` sem item aberto; `requirements.md` tinha só CHK031 aberto e foi marcado citando as tarefas 7.1 a 7.12.
- [x] 10.2.2 Conferir que a execução verde de 9.1 está registrada e que as tarefas manuais 9.2 a 9.5 têm estado explícito (concluídas ou pendentes com motivo), sem marcar por relato Feito: 9.1 registrada (seção 7 do `quickstart.md`, log citado em 9.1.2). Pendentes, sem marcar, todas manuais do operador: 9.2 (roteiro M1-M8, precisa do app aberto), 9.3 (segundo Mac), 9.4 (release no GitHub), 9.5 (PR e CI) e, por dependerem de 9.5, 7.6 a 7.8; 7.12.2 depende de nova execução do E2E ou de imprimir o motor.
- [x] 10.2.3 Conferir que o cabeçalho "Status" da spec e este backlog refletem o estado real Feito: o cabeçalho "Status" da `spec.md` estava desatualizado (citava a tarefa 1.8.2) e foi reescrito; este backlog reflete o estado real.

---

## Matriz de Dependencias

```mermaid
flowchart TD
    F1[Fase 1 - Requisitos: conflitos e ambiguidades]
    F2[Fase 2 - Requisitos: gaps]
    F3[Fase 3 - serve obsoleto]
    F4[Fase 4 - CI do desktop]
    F5[Fase 5 - Teste ponta a ponta]
    F6[Fase 6 - dmg]
    F7[Fase 7 - Hipoteses H-n]
    F8[Fase 8 - Documentacao]
    F9[Fase 9 - Aceitacao do operador]
    F10[Fase 10 - Fechamento]

    F1 --> F2
    F1 --> F3
    F1 --> F4
    F2 --> F5
    F2 --> F6
    F4 --> F7
    F5 --> F7
    F6 --> F7
    F3 --> F8
    F7 --> F8
    F8 --> F9
    F5 --> F9
    F6 --> F9
    F9 --> F10
    F8 --> F10
```

## Resumo Quantitativo

| Fase | Tarefas | Subtarefas | Criticidade |
|------|---------|------------|-------------|
| 1 - Requisitos: conflitos e ambiguidades | 9 | 39 | A/M |
| 2 - Requisitos: gaps | 9 | 32 | C/A/M |
| 3 - `serve` obsoleto | 2 | 8 | A/M |
| 4 - CI do desktop | 1 | 5 | A |
| 5 - Teste ponta a ponta | 6 | 26 | C/A |
| 6 - `.dmg` | 2 | 10 | A |
| 7 - Hipóteses H-n | 12 | 36 | C/A/M |
| 8 - Documentação | 5 | 20 | A/M |
| 9 - Aceitação do operador | 5 | 17 | A/M |
| 10 - Fechamento | 2 | 6 | C/A |
| **Total** | **53** | **199** | - |

## Escopo Coberto

| Item | Descricao | Fase |
|------|-----------|------|
| FR-001 a FR-007 | Teste ponta a ponta opt-in, etapas, isolamento, histórico, Markdown | 1, 2, 5 |
| FR-008 | Roteiro manual M1-M8 documentado; registro pelo operador sem bloquear (dec-037) | 1, 9 |
| FR-009 a FR-013, SC-003, SC-009 | `build:dmg`, assinatura ad hoc, SHA-256, commit, conteúdo só com o app | 1, 2, 6, 7, 8 |
| FR-011, SC-004 | Gatekeeper e quarentena, conferidos em segundo Mac (dec-038) | 1, 8, 9 |
| FR-012 | Publicação manual por release com SHA-256 e commit nas notas (dec-036) | 1, 8, 9 |
| FR-014 a FR-017, SC-005 | Job `desktop` em `macos-15` com `npm ci`, `cargo test --locked`, `npm test` | 1, 4, 7, 9 |
| FR-018 a FR-021, SC-006 | `README.md`, `CLAUDE.md`, `desktop/README.md`, conferência de comandos | 1, 2, 8 |
| FR-022 a FR-027, SC-007 | Aviso do `serve`, notas de obsolescência, registro da decisão | 1, 3, 8 |
| FR-028, SC-008 | Nada externo; critério observável de rede (1.3) | 1, 5 |
| FR-029 | `uv run pytest`, `cargo test`, `npm test` e E2E verde do operador (dec-037) | 1, 9, 10 |
| CHK001 a CHK034 (requirements) e CHK001 a CHK018 (security) | Conflitos, ambiguidades e gaps abertos viram tarefas de requisito | 1, 2 |
| H-6, H-8 a H-18 | Uma tarefa de validação por hipótese | 7 |
| Segurança S-1 a S-6 | Guarda de nome (S-1), SHA do `actions/checkout` (S-2), credenciais (S-3), integridade (S-4), shell (S-5), `npm ci` (S-6) | 2, 4, 5, 6, 8 |
| Tier de entrega usado na geração deste backlog | Não informado nos `args` (execução `/feature-00c`): backlog completo, sem omissão por tier | - |

## Escopo Excluido

| Item | Descricao | Motivo |
|------|-----------|--------|
| EX-01 | Embutir `stack/`, worker e ambiente Python no `.app` (FR-030 a FR-037 removidos) | block-003/dec-022: o `.dmg` só tem o `.app`; uv, Docker e repositório clonado são pré-requisitos |
| EX-02 | Workflow de release e automação de publicação | dec-036: publicação manual pelo operador; a feature só documenta o passo a passo |
| EX-03 | Atualizar `docs/briefing.md` | dec-039: fora desta feature |
| EX-04 | Remover `serve`, `web.py`, `static/index.html` e seus testes | block-002/dec-009: marcar como obsoleto |
| EX-05 | Automação de janela do app (ferramenta de teste de UI) | Clarifications Q1: roteiro manual; ferramenta nova seria outra feature com licença verificada |
| EX-06 | Notarização, identidade de desenvolvedor, Intel, universal, Windows, Linux, atualização automática | Fora de escopo da spec (FR-010 e "Fora de escopo") |
| EX-07 | `actions/cache` e job de CI em Linux | R14: licença do `actions/cache` não verificada; app só para macOS |
| EX-08 | Migração do `uv`/Docker ou empacotamento de modelos de conversão | Pré-requisitos documentados (FR-013) |

## FASE 11 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 11.1 Tolerar no volume do `.dmg` só as entradas ocultas observadas `[A]`

Ref: 7.3 (7.3.2), 1.6.1; spec SC-009; contracts/build-dmg.md passo 4 · tipo: `contradicts` · severidade: `MEDIUM`

SC-009 e o passo 4 do contrato dizem que as entradas ocultas criadas pelo bundler são "toleradas só as
observadas", e a tarefa 7.3.2 fechou a lista de tolerância em `.VolumeIcon.icns` (`research.md`, H-9). Em
`desktop/scripts/build-dmg.sh`, `check_volume_contents` aceita qualquer entrada oculta (o ramo `.*)` só a
lista), e `tests/test_build_dmg.py` afirma que um volume com `.DS_Store` (não observado) passa. Corrigir exige
mudar a lógica do ramo das entradas ocultas: reprovar, com mensagem em português, a oculta que não estiver na
lista observada, e ajustar o teste.

- [x] 11.1.1 Corrigir `desktop/scripts/build-dmg.sh` conforme 7.3.2 e SC-009: lista de tolerância com as entradas ocultas observadas (`.VolumeIcon.icns`), entrada oculta fora dela reprova o build com mensagem em português que diz como registrá-la; atualizar `tests/test_build_dmg.py` (oculta observada passa e é listada; oculta não observada reprova) e rodar `uv run pytest` Feito na onda-011: `TOLERATED_HIDDEN='.VolumeIcon.icns'` e `is_tolerated_hidden` em `build-dmg.sh` (oculta fora da lista reprova, em português); `tests/test_build_dmg.py` com `.VolumeIcon.icns` aceita e `test_volume_with_unobserved_hidden_entry_fails` (RED antes da correção, GREEN depois); frase da tolerância em `desktop/README.md`, "Build do `.dmg`". O build real não foi refeito nesta onda (a regra é conferida pelas funções isoladas, cenário 3.6).

<!-- converge-key: f0a3be76a13c -->
