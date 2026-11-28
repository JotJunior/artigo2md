# API Checklist: Gestão de projetos no app desktop (desktop-projects)

**Purpose**: validar a qualidade dos requisitos de consumo da `project-api` (contratos usados, erros, limites, coerência spec x plan x contratos). Valida os REQUISITOS, não a implementação.
**Created**: 2026-11-26
**Feature**: [spec.md](../spec.md) · [contracts/project-api-usage.md](../contracts/project-api-usage.md) · [contracts/commands.md](../contracts/commands.md)

## Completude e rastreabilidade dos contratos

- [x] CHK001 - Cada operação consumida tem método, caminho, corpo, resposta e fonte citados? [Completude, Spec §"Contratos da project-api que esta feature consome", Contracts/project-api-usage.md] {auto}
- [x] CHK002 - O conjunto de rotas permitidas na spec coincide com o conjunto realmente usado pelo plan? [Conflict, Spec §"Contratos…" ("Nada fora desta tabela pode ser usado"), Contracts/commands.md linha 76 e Contracts/project-api-usage.md linha 39] — `add_selection` chama `GET /v1/projects/{project_id}` (conferir `status = active`), rota que não consta na tabela da spec. Destino: `/clarify` (incluir a rota na spec ou remover o uso). {auto} — Resolvido na spec: tabela "Contratos…" (linha "Conferir que o projeto existe e está ativo") (execute-task FASE 1, 2026-11-26).
- [x] CHK003 - O corpo do pedido de "Processar documento" é descrito sem contradição entre FR-030, a tabela de contratos e SC-010? [Ambiguity, Spec §FR-030(b), SC-010] — a tabela e FR-030 dizem que o app não envia `engine` nem corpo no pedido por documento; SC-010 afirma que "o pedido enviado usa só os campos documentados (`engine` igual a `"auto"`, mais `not_processed` ou nenhum corpo extra)" sem separar projeto de documento. Destino: `/clarify`. {auto} — Resolvido na spec: SC-010 (execute-task FASE 1, 2026-11-26).
- [x] CHK004 - Todo valor concreto (limites 10 000 / 16 MiB / 1024 bytes, porta padrão 8778, `engine` = `auto`) tem fonte rastreável? [Rastreabilidade, Spec §"Regras gerais", FR-021; Plan §Limites (`paths.py:31`, `infra.py:32`, `stack/.env.example:28`)] {auto}
- [x] CHK005 - As interfaces novas (comandos Tauri, limites do cliente, DTOs IPC) estão rotuladas como proposta e separadas do que é API existente? [Consistência, Plan §Re-check Princípio V, Contracts/project-api-usage.md cabeçalho, Contracts/commands.md] {auto}

## Erros e limites

- [x] CHK006 - Os erros 400, 403, 404, 409, 413, 422, 503 e 500 e a falha de conexão têm tratamento exigido e verificação automatizada? [Cobertura, Spec §FR-006, FR-034, SC-005; Plan §Testes] {auto}
- [x] CHK007 - O tratamento de código de erro desconhecido ou de corpo fora do formato `{"error": …}` está definido? [Cobertura, Spec §FR-006; Contracts/project-api-usage.md §Conexão ("corpo que não siga esse formato → mensagem genérica")] {auto}
- [x] CHK008 - A apresentação de 403 `path_not_allowed` e 503 `data_dir_unavailable` ao abrir o Markdown está definida na spec? [Gap, Spec §FR-028, US4-4] — a tabela da spec lista os dois erros, mas FR-028 e US4 só definem `no_result` e `not_found`; o texto de `path_not_allowed` ("tratado como Arquivo não encontrado") existe apenas em `contracts/project-api-usage.md`. {auto} — Resolvido na spec: FR-028 e US4-8 (execute-task FASE 1, 2026-11-26).
- [x] CHK009 - Timeouts e tetos de resposta do cliente estão definidos? [Completude, Plan §Limites (`API_CONNECT_TIMEOUT_MS` 2 000, `API_REQUEST_TIMEOUT_MS` 60 000, `MAX_API_JSON_BYTES`) — marcados [PROPOSTA]] {auto}
- [x] CHK010 - A falha de um lote intermediário de registro tem comportamento definido (lotes já aceitos permanecem)? [Cobertura, Contracts/commands.md linha 84; Spec §FR-011 "sem desfazer os aceitos"] {auto}
- [x] CHK011 - Está definido o que mostrar quando `skipped` tem "muitos" itens ("ao menos a contagem e a primeira mensagem quando forem muitos")? [Ambiguity, Spec §FR-034] — "muitos" não tem limite numérico. {auto} — Resolvido na spec: FR-042 (execute-task FASE 1, 2026-11-26).
- [x] CHK012 - Está definido o tratamento de valores desconhecidos de `kind` e `mode` (só `status` tem regra)? [Gap, Spec §FR-023; Plan §Convenções de Borda ("desconhecido → Status desconhecido")] {auto} — Resolvido na spec: FR-043 (execute-task FASE 1, 2026-11-26).

## Semântica e consistência

- [x] CHK013 - A idempotência por (projeto, caminho) e o destino dos repetidos (`existing`) estão definidos e apresentados ao usuário? [Completude, Spec §FR-011, Edge Cases "Mesmo PDF adicionado duas vezes", SC-009] {auto}
- [x] CHK014 - A regra de unicidade de nome está atribuída à API, sem reimplementação no app? [Clareza, Spec §FR-005, FR-004] {auto}
- [x] CHK015 - O limite de tamanho do nome está tratado sem valor inventado? [Clareza, Spec §FR-004 (delegado à API: "nome longo demais" → mensagem da API; fonte `http-api.md` linha 46)] {auto}
- [x] CHK016 - A ordem cópia → registro (registrar só após copiar, com caminhos da cópia) está definida? [Consistência, Spec §FR-013, US5-1] {auto}
- [x] CHK017 - O momento de consultar o status (abrir, após ação, "Atualizar") e a exclusão do fluxo ao vivo estão definidos? [Completude, Spec §FR-024, L-4] {auto}
- [x] CHK018 - A aceitação de campos novos na resposta da API (compatibilidade futura) está definida? [Cobertura, Plan §Convenções de Borda ("sem `deny_unknown_fields`"), Contracts/project-api-usage.md §Conexão] {auto}
- [x] CHK019 - O critério de "API acessível" (200 e `status` igual a `ok`) está definido? [Mensurabilidade, Spec §tabela ("Saber se a API está no ar"), Contracts/project-api-usage.md §GET /health] {auto}
- [x] CHK020 - Os pedidos de "Processar" proíbem `engine` diferente de `auto` e rotas fora de FR-030? [Clareza, Spec §FR-030, FR-035, SC-010] {auto}
- [x] CHK021 - A ação de recuperação quando a pasta de dados do app difere da da stack (a API recusa o registro) é suficiente para o apetite de risco do produto? [Risco, Spec §L-1, Edge Cases "Pasta de dados configurada diferente"] — o app só orienta conferir "Configurações". {humano} — RESPONDIDO pelo operador (block-004 / dec-046, 2026-11-27): a orientação atual basta (FR-052); sem código.

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`/`[Ambiguity]`/`[Conflict]`).
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto.
- Gaps abertos: CHK002 (Conflict), CHK003 (Ambiguity), CHK008 (Gap), CHK011 (Ambiguity), CHK012 (Gap) — `[Ambiguity]`/`[Conflict]` → `/clarify`; `[Gap]` → `/create-tasks`.
