"""Isolamento de import da indexação (tarefa 6.7 de `document-index`; FR-006, FR-042).

No padrão de `tests/test_llm_isolation.py`: cada verificação roda num interpretador novo (`python -I`) e lê
`sys.modules`, porque o do pytest já pode ter carregado qualquer coisa.

- Os ramos de conversão (`convert`, `serve`, `doctor`, `worker`) e a API nunca carregam o filho de inferência, o
  download de modelos, `sentence_transformers`, `torch`, `transformers` nem `huggingface_hub` por causa desta feature.
- `embedding.contract` e `indexing` só usam a biblioteca padrão.
- O processo principal do `embed-worker` (serviço, filho como objeto, download) nunca carrega as bibliotecas de
  modelo: só o filho `spawn`, e só dentro do carregador real.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HEAVY = ("torch", "sentence_transformers", "transformers", "huggingface_hub", "numpy", "docling", "pymupdf4llm")
INFERENCE_MODULES = ("artigo2md.embedding.model_process", "artigo2md.embedding.download",
                     "artigo2md.embedding.service", "artigo2md.embedding.model_registry")


def _loaded(body: str, *, watch: tuple[str, ...], cwd: Path | None = None, env: dict | None = None) -> set[str]:
    """Módulos de `watch` (nome exato ou prefixo de pacote) presentes em `sys.modules` depois de `body`."""
    code = (
        "import sys, json\n"
        f"{body}\n"
        f"watch = {watch!r}\n"
        "print(json.dumps(sorted(m for m in sys.modules if any(m == w or m.startswith(w + '.') for w in watch))))\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True,
                          cwd=cwd or ROOT, env=env, timeout=180)
    return set(json.loads(done.stdout.strip().splitlines()[-1]))


# ── 6.7.1 ramos de conversão e API não carregam a inferência ───────────────────────────────────────────────
def test_importing_the_cli_loads_no_embedding_package_and_no_model_library():
    assert _loaded("import artigo2md.cli", watch=(*HEAVY, "artigo2md.embedding")) == set()


def test_convert_serve_and_doctor_branches_load_no_inference_module_or_model_library():
    body = (
        "import artigo2md.cli as cli, artigo2md.router, artigo2md.pdfscan, artigo2md.engines\n"
        "cli.cmd_serve = lambda args: 0\n"
        "cli.main(['doctor'])\n"
        "cli.main(['serve', '--port', '1'])\n"
    )
    assert _loaded(body, watch=(*INFERENCE_MODULES, "artigo2md.embedding", "sentence_transformers", "torch",
                                "huggingface_hub")) == set()


def test_convert_branch_running_a_real_conversion_loads_no_inference_module(tmp_path, article_pdf):
    body = (
        "from artigo2md import cli\n"
        f"assert cli.main(['convert', {str(article_pdf)!r}, '-o', {str(tmp_path / 'saida')!r}, '-e', 'markitdown']) == 0\n"
    )
    assert _loaded(body, watch=(*INFERENCE_MODULES, "artigo2md.embedding", "sentence_transformers")) == set()


def test_worker_branch_main_process_loads_no_inference_module():
    pytest.importorskip("pika")
    pytest.importorskip("psutil")
    body = (
        "import artigo2md.cli\n"
        "import artigo2md.jobqueue.service, artigo2md.jobqueue.slot, artigo2md.jobqueue.amqp\n"
    )
    assert _loaded(body, watch=(*INFERENCE_MODULES, "artigo2md.embedding", "sentence_transformers", "torch",
                                "huggingface_hub")) == set()


def test_the_api_loads_no_inference_module_or_model_library_even_when_serving():
    body = (
        "from fastapi.testclient import TestClient\n"
        "from artigo2md.api.app import create_app\n"
        "with TestClient(create_app(), base_url='http://127.0.0.1') as c:\n"
        "    assert c.get('/health').status_code == 200\n"
    )
    assert _loaded(body, watch=(*INFERENCE_MODULES, "sentence_transformers", "torch", "transformers",
                                "huggingface_hub")) == set()


# ── 6.7.2 contrato e indexação só biblioteca padrão ───────────────────────────────────────────────────────────
def _third_party_after(import_stmt: str) -> list[str]:
    code = (
        "import sys, json\n"
        "before = set(sys.modules)\n"
        f"{import_stmt}\n"
        "tops = {m.split('.')[0] for m in set(sys.modules) - before}\n"
        "print(json.dumps(sorted(t for t in tops if t not in sys.stdlib_module_names and t != 'artigo2md')))\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True, cwd=ROOT)
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_embedding_contract_imports_only_the_standard_library():
    assert _third_party_after("import artigo2md.embedding.contract") == []


def test_every_indexing_module_imports_only_the_standard_library():
    modules = sorted(p.stem for p in (ROOT / "src" / "artigo2md" / "indexing").glob("*.py") if p.stem != "__init__")
    assert modules, "pacote indexing vazio"
    statement = "\n".join(["import artigo2md.indexing", *[f"import artigo2md.indexing.{name}" for name in modules]])
    assert _third_party_after(statement) == []


# ── 6.7.3 o processo principal do embed-worker não carrega as bibliotecas de modelo ──────────────────────────
def test_the_embed_service_loads_no_model_library():
    body = "import artigo2md.embedding.service"
    assert _loaded(body, watch=HEAVY) == set()


def test_the_whole_embed_worker_main_process_loads_no_model_library_before_the_child_loads_them():
    pytest.importorskip("pika")
    pytest.importorskip("psutil")
    body = (
        "import artigo2md.cli\n"
        "from artigo2md.embedding import settings, topology, contract, service, model_process, download, model_registry\n"
        "child = model_process.ModelChild()\n"  # contexto `spawn` criado; nenhum filho iniciado
        "assert child.alive is False\n"
    )
    assert _loaded(body, watch=HEAVY) == set()


def test_only_the_spawned_child_may_import_the_model_libraries():
    """Estático: as bibliotecas de modelo aparecem só dentro de `load_real_backend`/`download`, nunca no nível do módulo."""
    import ast

    banned = {"torch", "sentence_transformers", "transformers", "huggingface_hub", "numpy"}
    offenders = []
    for path in sorted((ROOT / "src" / "artigo2md" / "embedding").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:  # só o nível do módulo
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            offenders += [f"{path.name}: {n}" for n in names if n.split(".")[0] in banned]
    assert offenders == []
