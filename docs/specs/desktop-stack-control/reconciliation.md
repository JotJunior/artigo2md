# Reconciliation log

Registro append-only das reconciliacoes desta feature (skill `reconcile-docs`).
Nao edite entradas existentes; cada execucao com alteracao anexa uma nova entrada.

## 2026-11-30

- Contagens: stale=9, removed=0, undocumented=1, possible-regression=1, unverifiable=1
- Documentos alterados: spec.md, plan.md, data-model.md, contracts/tauri-commands.md
- Resumo: reconciliação limitada aos três achados da FASE 15 de `tasks.md` (15.1.1, 15.2.1 e 15.3.1). O diagnóstico `dockerUntrusted` entrou na spec (FR-001, FR-002 e cenário 7 da US1); a regra de `ensure` que completa `ARTIGO2MD_DATA_DIR` num `.env` existente entrou no modelo de dados e no contrato dos comandos; três citações de linha de `error.rs` e `api.ts` foram reposicionadas, sem marcador. A decisão do dono do produto de 2026-11-30 de manter a regra de confiança M6 foi registrada em `plan.md`. Por instrução explícita do operador, fora da lista de documentos graváveis desta skill, `research.md` recebeu notas datadas nas Decisions 2, 3, 5 e 10 e `tasks.md` teve as três tarefas marcadas. Não alterados: FR-010 e US2-7 (texto MUST que o código excede com a exceção do `ensure`; seguem para `/clarify`) e o mapeamento do runtime para os quatro estados de FR-026 da Decision 10, que não tem fonte no código.

## 2026-12-10

- Contagens: stale=0, removed=0, undocumented=1, possible-regression=0, unverifiable=0
- Documentos alterados: spec.md, contracts/tauri-commands.md
- Resumo: reconciliação limitada à mudança de 'Parar infraestrutura' trazida por desktop-sharing (FR-006): novo FR-043 e parágrafo do contrato de stop_stack.

