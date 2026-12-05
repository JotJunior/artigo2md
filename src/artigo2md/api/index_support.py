"""Apoio comum às rotas e serviços do índice (feature `document-index`, tarefa 8.1).

- `ensure_project_writable`: regra de projeto arquivado (FR-035; contracts/http-index.md "Regras transversais",
  decisão do operador block-010): toda escrita do índice em projeto arquivado é 409 `project_archived`, exceto
  `DELETE /index` e `DELETE /projects/{id}` (`allow_archived=True`, sempre sob a trava). Leitura de status não chama
  esta função.
- `current_embedding_model`: modelo vigente registrado em `embedding_models` na primeira vez que a API o vê.

Não importa `artigo2md.embedding.*`, `torch` nem bibliotecas de modelo (isolamento da API, FR-029).
"""
from __future__ import annotations

from typing import Any

from .errors import ApiError

ARCHIVED_STATUS = "archived"


async def ensure_project_writable(store: Any, project_id: int, *, allow_archived: bool = False) -> Any:
    """Devolve o projeto; levanta 404 se não existe (pela tradução do store) e 409 `project_archived` se estiver
    arquivado e a operação não for uma das duas saídas permitidas (limpar o índice e excluir o projeto)."""
    project = await store.get_project(project_id)
    if project.status == ARCHIVED_STATUS and not allow_archived:
        raise ApiError("project_archived")
    return project


async def current_embedding_model(services: Any) -> Any:
    """Modelo de embeddings vigente (`ARTIGO2MD_EMBEDDING_MODEL`/`_REVISION`), registrado de forma idempotente."""
    return await services.get_embedding_model()
