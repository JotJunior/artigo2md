# Security Checklist: Fechamento da versão desktop (desktop-release)

**Purpose**: validar a qualidade dos requisitos de segurança e privacidade da feature (teste ponta a ponta com Docker, `.dmg` com assinatura ad hoc, CI, `serve` legado), incluindo os achados S-1 a S-6 do plano. Não testa implementação.
**Created**: 2026-12-01
**Feature**: [spec.md](../spec.md)

> Evidências conferidas nesta onda: `docs/specs/desktop-release/plan.md` (§Segurança, §Hipóteses); `research.md` R10-R15; `contracts/build-dmg.md`; `.github/workflows/tests.yml:4-12`; `desktop/src-tauri/src/stack/secret.rs:1-4`.

## Isolamento e perda de dados (S-1)

- [x] CHK001 - O critério que impede `down --volumes` sobre o projeto real (`artigo2md`) está escrito de forma verificável? [Completude, Plan §Segurança S-1; Research §R13.9] {auto} — a limpeza só roda depois de conferir que o projeto alvo é `artigo2md-e2e-<aleatório>` e, caso contrário, para sem apagar nada; sem `down --volumes` sem projeto explícito.
- [x] CHK002 - O método de "conferir o projeto alvo" está definido de modo único (rótulos dos containers ou `docker compose ls`) e há cenário que prova que o guarda recusa quando o nome é `artigo2md`? [Ambiguity, Plan §S-1; Quickstart §1] {auto} — o plano oferece duas formas ("ou") e o quickstart não tem cenário do guarda recusando a limpeza. Destino: `/create-tasks` (tarefa de teste do guarda, mais a escolha do método). Resolvido pela tarefa 2.5 (onda-008).
- [x] CHK003 - O plano de contingência quando o isolamento por `name:` falha (H-15) está especificado? [Assumption, Plan §Hipóteses H-15] {auto} — passar `COMPOSE_PROJECT_NAME` por outro meio sem tocar o app, ou bloqueio humano; combinado a S-1 impede apagar volumes reais.
- [x] CHK004 - Há requisito sobre resíduos do teste interrompido por sinal (container/volume do projeto `artigo2md-e2e-*` que sobrou) para a próxima execução e para a revisão de S-1? [Gap, Spec §FR-006, §SC-002; Research §R13.9] {auto} — cobre só pânico; ver CHK009 de `requirements.md`. Destino: `/create-tasks`. Resolvido pela tarefa 2.3 (onda-008).

## Credenciais e dados (S-3, Princípio I)

- [x] CHK005 - O requisito de credenciais do teste (aleatórias, arquivo 0600, tipo `Secret`, pasta apagada) está definido? [Completude, Plan §S-3; Spec §FR-006] {auto} — plano S-3; o tipo `Secret` existe (`desktop/src-tauri/src/stack/secret.rs:1-4`: sem `Debug`/`Display`/`Serialize`, valor só por `Secret::expose`).
- [x] CHK006 - Existe requisito verificável de que mensagens de falha, logs e saída do teste nunca contêm a senha ou a URL de conexão da stack do teste? [Gap, Plan §S-3; Spec §FR-007] {auto} — o plano diz "nunca impressa", mas nenhum cenário ou critério de aceite o verifica (os cenários de falha 1.4/1.5 não conferem ausência de segredo). Destino: `/create-tasks`. Resolvido pela tarefa 2.6 (onda-008).
- [x] CHK007 - Está especificado que os PDFs do teste são gerados e nunca saem da máquina? [Completude, Spec §FR-001, §Edge Cases (PDFs de teste), §FR-028] {auto} — FR-001 e a borda de fixtures.
- [x] CHK008 - O `.dmg` não introduz download nem telemetria? [Completude, Contract §Invariantes; Plan §Constitution Check I] {auto} — invariante: nada na rede além do que `tauri build` já faz (crates/pacotes travados).

## Cadeia de suprimentos e CI (S-2, S-6)

- [x] CHK009 - A regra de fixação por SHA da action `actions/checkout` no job novo e a origem do SHA estão especificadas? [Completude, Plan §S-2] {auto} — SHA do commit da tag `v7.0.1`, lido do repositório oficial no `execute-task`, "nunca escrito de memória"; o job `pytest` permanece sem mudança (FR-015), então a política mista (tag no antigo, SHA no novo) é intencional.
- [x] CHK010 - O escopo de permissões e gatilhos do job novo está limitado? [Completude, Research §R14; Plan §S-2] {auto} — `permissions: contents: read` no topo do workflow (`tests.yml:10-11`), gatilhos `pull_request` e `push` em `main` (`tests.yml:4-8`), sem `pull_request_target`, sem segredo.
- [x] CHK011 - O risco de scripts de instalação do `npm ci` está tratado? [Risco, Plan §S-6] {auto} — lockfile travado (`package-lock.json`), runner sem segredo, nada novo em relação ao uso local documentado; risco aceito no plano.
- [x] CHK012 - A procedência do `bundle_dmg.sh` e a licença das ferramentas do `.dmg` estão registradas? [Dependências, Research §R15, §R11] {auto} — vem do `@tauri-apps/cli` 2.12.6 (já `devDependency`, Apache-2.0/MIT, arquivos de licença listados); `codesign`/`hdiutil`/`shasum` são do macOS, só na máquina de build.

## Pacote `.dmg`: assinatura, integridade e Gatekeeper (S-4, S-5)

- [x] CHK013 - A assinatura ad hoc é exigida como pré-condição do build e o requisito proíbe relaxar a verificação? [Completude, Spec §FR-010; Plan §H-8; Contract §Sequência 3-4] {auto} — `verify:app` e `codesign --verify --deep --strict` no app de dentro do `.dmg`; "nunca relaxar FR-010"; sem identidade de desenvolvedor nem notarização.
- [x] CHK014 - O script do `.dmg` tem requisitos de robustez de shell (variáveis entre aspas, sem `eval`, `trap` de desmontagem, montagem só leitura)? [Completude, Plan §S-5; Contract §Sequência 4] {auto} — S-5 e contrato: `hdiutil attach -readonly -nobrowse`, "desmontar sempre, mesmo em falha".
- [x] CHK015 - O requisito de documentação da SHA-256 (FR-012) declara que ela prova integridade e não autoria, e orienta conferir a soma e o commit pelo repositório do projeto, não só pela página de download? [Gap, Spec §FR-012, §US2 cenário 4; Plan §S-4] {auto} — a medida existe só no plano (S-4); o FR-012 e o cenário 4 não a exigem. Destino: `/create-tasks` (tarefa de documentação, vinculada ao FR-012). Resolvido pela tarefa 2.8 (onda-008).
- [x] CHK016 - As instruções de Gatekeeper (FR-011) exigem conferir a SHA-256 antes de "Abrir Mesmo Assim" e proíbem recomendar desabilitar o Gatekeeper globalmente? [Gap, Spec §FR-011, §US2 cenários 3-4; Research §R12] {auto} — FR-011 exige apenas passos observados; a ordem verificar-antes-de-contornar e a proibição de recomendações globais não são requisitos. Destino: `/create-tasks`. Resolvido pela tarefa 2.9 (onda-008).
- [x] CHK017 - O requisito de assinatura quebrada tem cenário negativo no quickstart (build reprova)? [Cobertura, Spec §SC-003; Quickstart §3] {auto} — ver CHK006 de `requirements.md`; nenhum cenário provoca assinatura inválida. Destino: `/create-tasks`. Resolvido pela tarefa 2.2 (onda-008).

## `serve` legado

- [x] CHK018 - O aviso do `serve` está especificado sem exibir dado sensível e sem alterar o comportamento de rede (`LOCAL_HOSTS`, aviso de exposição)? [Completude, Spec §FR-022, §FR-023; Research §R10] {auto} — texto fixo, sem dados da execução; `cmd_serve` mantém o aviso "não tem senha" para hosts não locais (`src/artigo2md/cli.py`).

## Notes

- Itens abertos mapeados no `tasks.md` (onda-007): CHK002 -> tarefa 2.5, CHK004 -> 2.3, CHK006 -> 2.6, CHK015 -> 2.8, CHK016 -> 2.9, CHK017 -> 2.2; marcados só quando a tarefa for concluída.
- Nenhum item exige decisão do operador: todos os `{auto}` abertos viram tarefas (`[Gap]`) ou entram no `/clarify`.
- Os achados S-1 a S-6 estão todos representados: S-1 (CHK001-004), S-2 (CHK009-010), S-3 (CHK005-006), S-4 (CHK015), S-5 (CHK014), S-6 (CHK011).
- Onda-008: CHK002, 004, 006, 015, 016 e 017 resolvidos pelas tarefas 2.5, 2.3, 2.6, 2.8, 2.9 e 2.2 (requisitos, plano, quickstart e contrato atualizados); nenhum item aberto neste checklist.
