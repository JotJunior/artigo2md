"""Programa fixo lido pelo app desktop (feature desktop-index, tarefa 4.1; contracts/external-processes.md §3).

Executado como `<uv> run --no-sync --project <repo> python -I -c <este arquivo>`. Importa só o registro de integridade
dos modelos de indexação (biblioteca padrão, sem rede, sem torch) e imprime UMA linha JSON:
`{"models": [{"repo_id", "revision", "bytes"}], "total_bytes"}`. Nenhum valor vem da pessoa.
"""
import json

from artigo2md.embedding.model_registry import MODELS

models = [
    {
        "repo_id": model.repo_id,
        "revision": model.revision,
        "bytes": sum(entry.size for entry in model.files),
    }
    for model in MODELS
]
print(json.dumps({"models": models, "total_bytes": sum(item["bytes"] for item in models)}, separators=(",", ":")))
