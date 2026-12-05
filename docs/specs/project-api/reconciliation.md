# Reconciliation log

Registro append-only das reconciliacoes desta feature (skill `reconcile-docs`).
Nao edite entradas existentes; cada execucao com alteracao anexa uma nova entrada.

## 2026-12-05

- Contagens: stale=2, removed=0, undocumented=3, possible-regression=0, unverifiable=0
- Documentos alterados: spec.md, contracts/http-api.md
- Resumo: DELETE de projeto passa pela trava do índice (409 de confirmação, auditoria fora da cascata), archive cancela runs de indexação, rotas do índice e da busca remetem ao contrato document-index, CORS inclui os 3 cabeçalhos de confirmação.

