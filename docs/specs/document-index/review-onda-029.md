# Relatorio de Status das Tarefas — document-index

**Data:** 2026-12-05
**Projeto:** artigo2md
**Tipo:** Misto (codigo + documentacao)
**Arquivo de Tarefas:** docs/specs/document-index/tasks.md
**Onda:** onda-029 (review-task, etapa terminal da execucao feature-00c)

---

## Resumo Executivo

| Metrica | Valor |
|---------|-------|
| Fases | 14 |
| Tarefas (`### N.M`) | 75 |
| Subtarefas | 333 |
| Concluidas | 333 (100%) |
| Finalizadas nesta sessao | 0 (nenhuma inconsistencia checkbox x evidencia encontrada) |
| Em progresso | 0 |
| Pendentes | 0 |
| Bloqueadas | 0 |
| Criticidade (tarefas) | [C] 10, [A] 60, [M] 5 |

Gate de testes (`uv run pytest`, via `gate-verify.sh run`): onda-027 `gate=pass exit=0` (log lido: 3722 passed, 196 skipped); onda-028 `gate=pass exit=0`.

## Convergencia (4.9)

Veredito (`converge-status.sh check`): `converged` (outcome=clean, provenance=gate, onda-028, dec-102). Sem finding `converge-pending`.

## Progresso por Fase

| Fase | Subtarefas | Concluidas | % |
|------|-----------:|-----------:|--:|
| 1 - Requisitos: decisoes do operador e conflito aberto | 18 | 18 | 100% |
| 2 - Requisitos: contratos, limites e politica | 48 | 48 | 100% |
| 3 - Fundacao: imagem do banco, dependencias e fatos | 22 | 22 | 100% |
| 4 - Banco: migracao 0005 e camada `store` | 24 | 24 | 100% |
| 5 - Logica pura da indexacao (`indexing/`) | 21 | 21 | 100% |
| 6 - Worker de embeddings (`embedding/`) | 35 | 35 | 100% |
| 7 - Indice de teste isolado (FR-033) | 14 | 14 | 100% |
| 8 - API de indexacao | 43 | 43 | 100% |
| 9 - Busca hibrida | 19 | 19 | 100% |
| 10 - Trava contra remocao em massa | 24 | 24 | 100% |
| 11 - Ciclo de vida do acervo | 13 | 13 | 100% |
| 12 - Medicao e calibracao | 20 | 20 | 100% |
| 13 - Testes de integracao e aceitacao | 24 | 24 | 100% |
| 14 - Documentacao e fechamento | 8 | 8 | 100% |

## Selecao de modelo (model-routing) — verbatim de `model-routing-report.sh aggregate`

Por subagente: Total 2 (clarify-asker manter-atual; clarify-answerer fallback-default, 50%).

Por onda (ondas 001-026 roteadas; as ondas 027-029 nao aparecem na agregacao do helper): total 27; aplicado haiku/sonnet/opus/manter-atual = 0/24/3/0 (opus nas 3 ondas de `plan`); origem mapa/refino/override/fallback = 27/0/0/0; fallback 0%; override 0%; divergencias sugerido!=aplicado: 0 (rotuladas 0, **sem rotulo 0** — SC-006 ok). Taxa de aplicacao primaria (mapa+refino) = 100%. Cruzamento com tokens: omitido (nenhuma onda tem `agent_usage`; metrica nao coletada).

## Reconciliacao .tasks[] x tasks.md (4.6)

- Divergencia antes do back-fill: **8** tasks concluidas ausentes de `.tasks[]` (3.3, 6.8, 7.1, 7.2, 7.3, 7.4, 14.1, 14.2) — finding `task-outcome-nao-gravado` (o `record-task` ao vivo foi pulado nessas tasks). Sanado por `state-ondas.sh reconcile-tasks` (8 back-filled; dry-run posterior: 0).
- Finding adicional: o registro de `13.5` em `.tasks[]` estava `fail` (parcial da onda-024, tarefa depois fechada em onda-025 com block-014/015, dec-091/092/096). Corrigido para `pass` via `record_task` (source `review-task-reconcile`, onda-029).
- Completude pos-reconcile: 99 entradas unicas em `.tasks[]` (75 ids no formato `N.M`, todas cobertas, mais 24 ids de outro formato), 99 pass, 0 fail; 8 entradas com `source=reconcile` (as back-filled acima).

## Half-records (`state-decisions-reconcile.sh check`)

exit 0, saida vazia: **0 half-records pendentes**.

## Decisoes estruturais e anomalias de governanca (4.8)

Total de decisoes estruturais: 4 (dec-020, dec-021, dec-025, dec-026). Total de anomalias: 0 (esperado 0 — SC-002).

## Recomendacoes

### Acoes imediatas
1. Nenhuma tarefa pendente: feature pronta para o operador decidir commit/PR (nada foi commitado; `atomic_commit_enabled=false`).
2. Recorrencia de `task-outcome-nao-gravado` (8 de 75): reforcar o `record-task` apos cada execute-task em futuras features.

### Pendencias conhecidas fora desta feature
- 2 falhas da `main` (test_store_page_map_integration::test_result_without_map_has_null_status_and_unavailable_has_no_row e test_store_repository_integration::test_atomicity_state_result_and_event_all_or_nothing) — dec-092, PR separado.
- Limites das medicoes da FASE 12: acervo sintetico, ate 4802 trechos e 4 clientes; `batch_timeout` nao derivado.
- "Volume incompativel" de outra major do Postgres nao exercitado.
- dec-095: Scenario 10 sem `--test-scope`.
- Spec `container-stack`: FR-008 e research.md/tasks.md desatualizados (achado do analyze, fora da allowlist do reconcile-docs).
- Desvios de protocolo registrados: execute-task invocada depois do codigo nas ondas 021 e 023.
- NADA foi commitado (commit/PR so quando o operador pedir).
