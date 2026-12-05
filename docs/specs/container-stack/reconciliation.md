# Reconciliation log

Registro append-only das reconciliacoes desta feature (skill `reconcile-docs`).
Nao edite entradas existentes; cada execucao com alteracao anexa uma nova entrada.

## 2026-12-05

- Contagens: stale=3, removed=0, undocumented=1, possible-regression=0, unverifiable=0
- Documentos alterados: spec.md, plan.md, data-model.md, contracts/stack-scripts.md
- Resumo: imagem do Postgres passou de postgres:18-trixie para pgvector/pgvector com digest fixado (stack/compose.yaml:21); novo FR-016 descreve a troca preservando o volume e a migração 0005 em transação única.

