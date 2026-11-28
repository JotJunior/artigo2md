# Contracts: desktop-processing — uso da project-api (EXISTENTE)

> **EXISTENTE** — descreve rotas que a project-api **já** expõe; nada aqui é proposto. Fonte única:
> `docs/specs/project-api/contracts/http-api.md`, `docs/specs/project-api/contracts/live-events.md` e o código
> `src/artigo2md/api/routes/{jobs,results,events,status}.py`, `src/artigo2md/api/live.py`,
> `src/artigo2md/api/errors.py`, `src/artigo2md/store/models.py`. As rotas de projetos, fontes, documentos e
> "Processar" continuam da `desktop-projects` (`docs/specs/desktop-projects/contracts/project-api-usage.md`).
> Formatos dos corpos: `../data-model.md`, seção 1. Nenhuma rota, campo, evento ou código fora deste arquivo é
> usado (FR-002); um teste confere as rotas e corpos enviados contra esta tabela (SC-008).

## Conexão

Igual à da `desktop-projects`: só o núcleo Rust fala com a API, sempre `http://127.0.0.1:<porta>`, porta lida de
`project_config::client_for` (configuração única da `desktop-stack-control`), sem proxy, sem seguir
redirecionamento, sem `Origin` (cliente nativo aceito, `http-api.md`, "Regras gerais"). Ids de caminho: inteiro
1..2**63-1 (fonte: `routes/jobs.py:38,41-43`); `0` não chama a API.

## Rotas consumidas

| # | Método e caminho | Corpo enviado | Sucesso | Erros tratados | Fonte |
|---|------------------|---------------|---------|----------------|-------|
| A1 | `GET /v1/projects/{project_id}/documents` | — | 200 `{"documents": [DocumentStatus]}` | 404 `not_found` | `http-api.md`; já usada pela `desktop-projects` |
| A2 | `GET /v1/projects/{project_id}/events` | — | 200 `text/event-stream` | 404 `not_found`, 503 `too_many_streams` (JSON, antes de abrir) | `routes/events.py:30-41`; `live.py`; `errors.py:50` |
| A3 | `GET /v1/jobs/{job_id}` | — | 200 `Job` | 404 `not_found` | `routes/jobs.py:245` |
| A4 | `POST /v1/jobs/{job_id}/cancel` | nenhum | 200 `Job` | 404 `not_found`, 409 `invalid_transition` | `routes/jobs.py:251-258` |
| A5 | `GET /v1/jobs/{job_id}/attempts` | — | 200 `{"attempts": [Attempt]}` | 404 `not_found` | `routes/jobs.py:261-264` |
| A6 | `GET /v1/documents/{document_id}/result` | — | 200 `{"result": Result, "attempts": [Attempt]}` | 404 `no_result`, 404 `not_found` | `routes/results.py:81-93` |
| A7 | `GET /v1/jobs/{job_id}/result` | — | 200 `Result` | 404 `no_result`, 404 `not_found` | `routes/results.py:96` |
| A8 | `GET /v1/documents/{document_id}/history?limit=100&offset=<n>` | — | 200 `{"events": [HistoryEvent]}` | 400 `invalid_request`, 404 `not_found` | `routes/results.py:117-126`; faixa `routes/results.py:32,39-40` |
| A9 | `POST /v1/documents/{document_id}/jobs` | `{"engine": "<motor>"}` | 202 `Job` | 404 `not_found`, 409 `active_job_exists`, 422 `validation_failed`, 503 `broker_unavailable` (com `"job": Job` no corpo) | `routes/jobs.py:171-185`; `JobBody` `routes/jobs.py:54-57` |
| A10 | `GET /v1/projects/{project_id}/export` | — | 200 `application/zip`, `Content-Disposition: attachment; filename="projeto-<project_id>.zip"`, `Content-Length` | 404 `no_result`, 404 `not_found`, 409 `export_in_progress`, 413 `payload_too_large`, 503 `data_dir_unavailable`, 503 `data_dir_permission_denied` | `routes/results.py:156-200`; `api/export.py:30,35`; `errors.py:46` |
| A11 | `GET /v1/status` | — | 200 `{"consumer": {"connected", "last_event_at"}, "publisher": {"connected"}}` | — | `routes/status.py:17-26` |

`<motor>` ∈ `auto`, `docling`, `pymupdf`, `mineru`, `markitdown` (fonte: `store/models.py:21`, `REQUESTED_ENGINES`).
O app nunca envia `document_ids`, `not_processed` nem outro campo em A9 (o corpo aceita só `engine`,
`extra="forbid"`, `routes/jobs.py:54-57`). A7 e o `GET /v1/projects/{project_id}/history` da API não são
necessários pelo desenho atual; A7 fica listada porque está na tabela da spec, sem uso obrigatório.

## A2 — Fluxo ao vivo

- Quadro: `event: <nome>\ndata: <JSON numa linha>\n\n`; comentário `: keep-alive\n\n` a cada 15 s; sem `id:` nem
  `Last-Event-ID` (fonte: `live.py:33-34,81`; `live-events.md`).
- Eventos: `progress`, `job_state`, `warning` (fonte: `live.py:36-38`; campos em `../data-model.md`, LiveEvent).
- Cliente que não consome tem a conexão encerrada (fila de 1000 por assinante, fonte: `live.py:32,56,66`).
- Arquivar: um `job_state cancelled` por job e o fluxo continua; excluir: idem e o fluxo é encerrado, reconexão
  → 404 `not_found` (fonte: `live-events.md`, linhas de Arquivar/Excluir).
- Os eventos são sinais; a fonte de verdade é A1 (fonte: `live-events.md`).

## Corpo de erro

`{"error": {"code": str, "message": str}}`, `message` em português (fonte: `http-api.md`, "Corpo de erro"),
classificado por `api_client::classify_error` (herdado, sem mudança).
