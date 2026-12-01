# Reconciliation log

Registro append-only das reconciliacoes desta feature (skill `reconcile-docs`).
Nao edite entradas existentes; cada execucao com alteracao anexa uma nova entrada.

## 2026-11-30

- Contagens: stale=9, removed=0, undocumented=0, possible-regression=0, unverifiable=0
- Documentos alterados: spec.md, plan.md, data-model.md, quickstart.md
- Resumo: reconciliação parcial, limitada a dez diferenças apontadas por uma auditoria estática de 2026-11-30 (não é uma reconciliação completa da feature). Textos de tela citados passaram a ser os que o app mostra (estado vazio do projeto, botão "Cancelar operação", rótulos e marcas de status); os cenários US4-4, US7-5 e US7-7 e o FR-035 foram alinhados ao contrato e ao código (404 `not_found` no Markdown, 503 `broker_unavailable` com job, aba "Processamento" da `desktop-processing`); o plano passou a citar `on_window_event` e `ProjectDetail` como lugar do limite de FR-042; o modelo de dados ganhou o motivo `outsideFolder`. Por instrução explícita da tarefa que pediu esta reconciliação, fora da lista de documentos graváveis da skill, `research.md` (Decision 4) recebeu a mesma correção de `on_window_event` e a linha da tarefa 7.3.3 de `tasks.md` recebeu uma nota datada. Ficou só relatado, sem edição: o caso de borda do 403 no registro de cópia (`spec.md`, "Pasta de dados configurada diferente da usada pela stack").

