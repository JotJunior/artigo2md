# Security Checklist: Gestão de projetos no app desktop (desktop-projects)

**Purpose**: validar a qualidade dos requisitos de segurança e privacidade (rede só em loopback, confinamento de disco, dados não confiáveis, Markdown, dependências). Valida os REQUISITOS, não a implementação.
**Created**: 2026-11-26
**Feature**: [spec.md](../spec.md) · [plan.md](../plan.md) §"Superfície de segurança para o gate owasp-security"

## Rede e fronteira de confiança

- [x] CHK001 - O único destino de rede permitido está definido de forma não ambígua e cobre imagens, fontes e scripts? [Clareza, Spec §FR-001, SC-006] {auto}
- [x] CHK002 - Proxy, redirecionamento e host variável (SSRF) têm requisito de controle? [Cobertura, Plan §Superfície de segurança (linha "SSRF"), Contracts/project-api-usage.md §Conexão] {auto}
- [x] CHK003 - O requisito de que CSP e capability do webview permanecem sem acréscimo é verificável? [Mensurabilidade, Plan §Arquitetura/Rede e §Testes (`security-config.test.ts`)] {auto}
- [x] CHK004 - Está definido que o webview não fornece caminho absoluto, URL ou host como entrada de comando? [Completude, Plan §Arquitetura "Fronteira de confiança"] {auto}
- [x] CHK005 - O tratamento da resposta da API como dado não confiável antes de tocar o disco (`try_exists`, listagem do `refresh_source`) está definido? [Cobertura, Plan §Superfície de segurança (linha "Caminho vindo da API")] {auto}
- [x] CHK006 - Está definido o risco de a porta configurada apontar para outro serviço de loopback e o que nunca é enviado a ele? [Cobertura, Plan §Superfície de segurança (linha "Porta apontando para outro serviço")] {auto} — Atualizado em 2026-11-27 (dec-052): a porta é a `ARTIGO2MD_API_PORT` da configuração da infraestrutura, não mais uma escolha própria do app; o risco e o controle (nada além dos corpos documentados) permanecem.
- [x] CHK007 - O risco residual aceito no plan (serviço hostil na porta escolhida; TOCTOU entre canonizar e escrever) foi aceito explicitamente pelo dono do produto? [Risco, Plan §Superfície de segurança, linhas 96 e 104] {humano} — RESPONDIDO pelo operador (block-004 / dec-047, 2026-11-27): os dois riscos residuais foram aceitos; registro em `plan.md`, seção "Aceite do risco residual".

## Disco e arquivos do usuário

- [x] CHK008 - Está proibido modificar, mover, renomear ou apagar arquivos originais, com verificação objetiva? [Completude, Spec §FR-002, SC-004] {auto}
- [x] CHK009 - O confinamento da cópia a `<pasta de dados>/sources/<id do projeto>/` (sem `..`, sem atalho) está definido? [Clareza, Spec §FR-014, FR-033] {auto}
- [x] CHK010 - A proibição de sobrescrever arquivo existente e a preservação em colisão de nomes estão definidas? [Completude, Spec §FR-015, US5-4] {auto}
- [x] CHK011 - O tratamento de cópia parcial (não registrar, remover) está definido? [Cobertura, Spec §FR-016, US5-6] {auto}
- [x] CHK012 - Há requisito sobre arquivo parcial deixado quando o app é encerrado no meio de uma cópia (sem passar pelo caminho de falha)? [Gap, Spec §FR-016; Research §Decision 6 (linha 175) só menciona o nome parcial)] — FR-016 trata falha, não encerramento do app. {auto} — Resolvido na spec: FR-044 (execute-task FASE 1, 2026-11-26).
- [x] CHK013 - Os requisitos sobre a pasta de dados escolhida vão além de "existe" (ser diretório, ser gravável, não ser raiz do disco ou da pasta pessoal)? [Gap, Spec §FR-021, US5-10] — FR-021 diz que o app não valida além da existência; falta de permissão só aparece depois, como falha de cópia (FR-016). {auto} — Resolvido na spec: FR-021 e US5-11 (execute-task FASE 1, 2026-11-26). **Atualizado em 2026-11-27 (dec-052)**: a validação da escolha da pasta (diretório, gravável, raiz, pasta pessoal) passou a ser a da `desktop-stack-control` (`stack/data_dir.rs::check`, erro `dataDirInvalid`); esta feature só confere, antes de copiar, que a pasta existe, é diretório e tem o caminho preenchido (`dataDirUnavailable`; regra aceita pelo operador em 2026-11-28, dec-057).
- [x] CHK014 - A regra de atalhos simbólicos é a mesma na spec e na pesquisa? [Consistência, Spec §FR-010, FR-046, Edge Cases "Atalhos simbólicos"; Research §Decision 5] — resolvido pelo operador (block-003 / dec-030, opção 2). Spec FR-046: "a decisão \"dentro da pasta\" MUST ser tomada sobre o caminho CANÔNICO do destino (`canonicalize`), comparado por componentes com o caminho canônico da pasta escolhida, nunca por prefixo de texto"; "para arquivo avulso ... o app MUST resolver o atalho e registrar o caminho canônico". Research Decision 5 reescrita no mesmo sentido. {auto}
- [x] CHK015 - O tratamento de nomes de arquivo que não são UTF-8 está definido na spec? [Gap, Spec §Edge Cases "Nome de arquivo com acentos"; Research §Decision 5 os registra como ignorados] — a spec só cobre acentos Unicode. {auto} — Resolvido na spec: FR-045 (execute-task FASE 1, 2026-11-26).

## Dados, erros e privacidade

- [x] CHK016 - Nenhum documento pode sair da máquina e a regra está ligada ao princípio da constitution? [Completude, Spec §FR-001, CLAUDE.md do projeto ("100% local"), Plan §Constitution Check I] {auto}
- [x] CHK017 - Mensagens de erro não expõem pilha, senha nem caminho interno do container, com exceções de exibição declaradas? [Cobertura, Spec §FR-006; Plan §Arquitetura (a exceção de saída; a segunda, `DataDirInfo.path`, saiu com a dec-052), §Superfície ("Vazamento de detalhe técnico")] {auto}
- [x] CHK018 - A leitura de `stack/.env` está restrita e é verificada por teste? [Mensurabilidade, Spec §FR-021(c), SC-011; Plan §Testes] {auto} — **Reescrito em 2026-11-27 (dec-052)**: a proibição anterior ("o app nunca lê o `stack/.env`") foi substituída; o app lê o `.env` apenas pelo código da `desktop-stack-control` (`get_stack_settings`, via `project_config.rs`) e só `ARTIGO2MD_DATA_DIR` e `ARTIGO2MD_API_PORT`; verificação por testes em `project_config.rs`.
- [x] CHK019 - A exclusão de projetos está explicitamente fora do escopo, com motivo? [Clareza, Spec §FR-020] {auto}
- [x] CHK020 - O conteúdo permitido no log local (caminhos de PDFs do usuário, textos técnicos) e sua retenção estão definidos? [Gap, Plan §Superfície ("texto técnico só no log local")] — nenhum requisito descreve o que entra no log nem por quanto tempo. {humano} — RESPONDIDO pelo operador (block-004 / dec-048, 2026-11-27): log mínimo, sem caminhos de PDFs nem `message` da API, retenção do log existente (FR-048); teste Rust em `add_commands.rs`.

## Markdown e interface

- [x] CHK021 - O Markdown de resultado tem requisito contra execução de conteúdo (HTML bruto como texto, links inativos, imagens remotas bloqueadas)? [Completude, Spec §FR-029, US4-5, US4-6; Plan §Superfície ("XSS no Markdown")] {auto}
- [x] CHK022 - Há tetos de recurso para resposta JSON, Markdown e timeouts? [Cobertura, Plan §Limites, §Superfície ("Exaustão de memória")] {auto}
- [x] CHK023 - A seleção de pastas por token (uso único, quantidade máxima) está definida? [Completude, Plan §Limites (`MAX_PENDING_SELECTIONS` 16), §Arquitetura] {auto}

## Dependências

- [x] CHK024 - O requisito de licença permissiva para dependência nova e o ponto de verificação estão definidos? [Completude, Spec §FR-032; Plan §Constitution Check II ("`cargo tree` na implementação; licença fora do princípio → bloqueio humano")] {auto}
- [x] CHK025 - A dependência nova tem versão fixada e features mínimas (sem proxy de sistema)? [Clareza, Plan §Technical Context (`reqwest =0.13.5`, `default-features = false`, `["json"]`)] {auto}

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`/`[Ambiguity]`).
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto (CHK007, CHK020).
- Gaps abertos: CHK012, CHK013, CHK015 (Gap), CHK014 (Ambiguity) — `[Gap]` → `/create-tasks`; `[Ambiguity]` → `/clarify`.
