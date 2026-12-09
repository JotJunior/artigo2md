"""Isolamento de import do gateway externo (chat-gateway, tarefas 8.2.1 e 8.2.4; FR-004, FR-005, dec-017; research D2 e D12).

No padrão de `tests/test_chat_isolation.py`: cada verificação roda num interpretador novo (`python -I`) e lê `sys.modules`.

- `artigo2md.gateway` não importa `store`, `llm`, `asyncpg`, torch, sentence-transformers, transformers, docling nem
  pymupdf4llm (nem a API, embeddings, índice, fila ou conversão), mesmo depois de montar o app e atender todas as rotas;
- o código do gateway não conhece o token do app nem a chave do LLM: só lê variáveis `ARTIGO2MD_GATEWAY_*`;
- `convert`, `serve`, `doctor` e `worker` nunca importam o pacote do gateway, e a API também não.
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATEWAY_DIR = ROOT / "src" / "artigo2md" / "gateway"
FORBIDDEN_TOP = ("asyncpg", "torch", "sentence_transformers", "transformers", "huggingface_hub", "docling", "pymupdf4llm",
                 "pymupdf", "pypdfium2", "markitdown", "pika", "psutil")
FORBIDDEN_PACKAGES = ("artigo2md.store", "artigo2md.llm", "artigo2md.api", "artigo2md.embedding", "artigo2md.indexing",
                      "artigo2md.jobqueue", "artigo2md.router", "artigo2md.engines", "artigo2md.pdfscan", "artigo2md.worker",
                      "artigo2md.web", "artigo2md.cli")


def _loaded(body: str, *watch: str) -> set[str]:
    code = (
        "import sys, json\n"
        f"{body}\n"
        f"watch = {watch!r}\n"
        "print(json.dumps(sorted(m for m in sys.modules if any(m == w or m.startswith(w + '.') for w in watch))))\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True, cwd=ROOT, timeout=180)
    return set(json.loads(done.stdout.strip().splitlines()[-1]))


def _gateway_modules() -> list[str]:
    return sorted(f"artigo2md.gateway.{path.stem}" for path in GATEWAY_DIR.glob("*.py") if path.stem != "__init__")


def test_the_gateway_package_has_the_modules_to_check():
    assert {"app", "config", "edge", "errors", "origin_limiter", "projection", "reporter", "routes", "sse", "upstream"} <= {
        name.rsplit(".", 1)[1] for name in _gateway_modules()}


def test_importing_every_gateway_module_loads_no_store_llm_database_model_or_conversion_library():
    body = "import importlib\n" + "".join(f"importlib.import_module({m!r})\n" for m in ["artigo2md.gateway", *_gateway_modules()])
    assert _loaded(body, *FORBIDDEN_TOP, *FORBIDDEN_PACKAGES) == set()


def test_building_the_app_and_serving_every_route_loads_nothing_forbidden():
    body = (
        "import httpx\n"
        "from starlette.testclient import TestClient\n"
        "from artigo2md.gateway.app import create_app\n"
        "from artigo2md.gateway.config import EdgeConfig\n"
        "cfg = EdgeConfig.from_env({'ARTIGO2MD_GATEWAY_ENGINE_KEY': 'k' * 20, 'ARTIGO2MD_GATEWAY_API_URL': 'http://api:8000'})\n"
        "conv = {'id': 1, 'project_id': 3, 'project_name': 'p', 'title': None, 'mode': 'full', 'created_at': 'a', 'updated_at': 'b',"
        " 'generating': False}\n"
        "def handler(request):\n"
        "    if request.url.path.endswith('/messages') and request.method == 'POST':\n"
        "        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=b'')\n"
        "    if request.url.path.endswith('/messages'):\n"
        "        return httpx.Response(200, json={'messages': []})\n"
        "    return httpx.Response(201 if request.method == 'POST' else 200, json=conv)\n"
        "client = TestClient(create_app(cfg, transport=httpx.MockTransport(handler)), raise_server_exceptions=False)\n"
        "auth = {'Authorization': 'Bearer a2m_gw_' + 'A' * 43}\n"
        "assert client.get('/health').status_code == 200\n"
        "assert client.post('/v1/conversations', json={'project_id': 3}, headers=auth).status_code == 201\n"
        "assert client.get('/v1/conversations/1', headers=auth).status_code == 200\n"
        "assert client.get('/v1/conversations/1/messages', headers=auth).status_code == 200\n"
        "assert client.post('/v1/conversations/1/messages', json={'content': 'x'}, headers=auth).status_code == 200\n"
        "assert client.get('/inexistente').status_code == 404\n"
    )
    assert _loaded(body, *FORBIDDEN_TOP, *FORBIDDEN_PACKAGES) == set()


def _imports(path: Path) -> set[str]:
    """Módulos absolutos importados por `path` (import relativo resolvido contra o pacote do próprio arquivo)."""
    package = ".".join(path.relative_to(ROOT / "src").with_suffix("").parts[:-1])
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")[: len(package.split(".")) - (node.level - 1)]
                module = ".".join([*base, node.module] if node.module else base)
                found.add(module)
                found |= {f"{module}.{alias.name}" for alias in node.names}
            else:
                found.add(node.module or "")
    return found


def _under(module: str, prefixes: tuple[str, ...]) -> bool:
    return any(module == item or module.startswith(item + ".") for item in prefixes)


def test_no_gateway_source_imports_a_forbidden_module():
    forbidden = (*FORBIDDEN_TOP, *FORBIDDEN_PACKAGES)
    for path in sorted(GATEWAY_DIR.glob("*.py")):
        for module in _imports(path):
            assert not _under(module, forbidden), f"{path.name}: {module}"
            if module.startswith("artigo2md"):
                assert _under(module, ("artigo2md", "artigo2md.gateway")) and module in {"artigo2md", "artigo2md.__version__"} or \
                    module.startswith("artigo2md.gateway"), f"{path.name}: importa fora do pacote: {module}"


def _code_names(path: Path) -> list[str]:
    """Identificadores e textos do CÓDIGO (sem docstrings nem comentários)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value) for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body
        and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
    }
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.append(node.id)
        elif isinstance(node, ast.Attribute):
            names.append(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            names.append(node.value)
    return names


def test_the_gateway_code_never_names_the_app_token_the_llm_key_or_database_credentials():
    pattern = re.compile(r"APP_TOKEN|ANTHROPIC|API_KEY|(?<![A-Za-z])LLM(?![A-Za-z])|OLLAMA|POSTGRES|RABBITMQ|DATA_DIR", re.IGNORECASE)
    for path in sorted(GATEWAY_DIR.glob("*.py")):
        offenders = [name for name in _code_names(path) if pattern.search(name) and len(name) < 120]
        assert offenders == [], f"{path.name}: {offenders}"


def test_the_gateway_only_reads_gateway_environment_variables():
    names = set()
    for path in sorted(GATEWAY_DIR.glob("*.py")):
        names |= set(re.findall(r'"(ARTIGO2MD_[A-Z0-9_]+)"', path.read_text(encoding="utf-8")))
    assert names and all(name.startswith("ARTIGO2MD_GATEWAY_") for name in names), sorted(names)
    assert "os.environ" not in (GATEWAY_DIR / "config.py").read_text(encoding="utf-8").replace("`", "")  # config só recebe o mapa


def test_conversion_branches_never_import_the_gateway():
    """`convert`, `serve`, `doctor` e `worker`: nenhum carrega `artigo2md.gateway`."""
    body = (
        "import artigo2md.cli as cli, artigo2md.router, artigo2md.pdfscan, artigo2md.engines, artigo2md.web\n"
        "import artigo2md.worker, artigo2md.jobqueue.service, artigo2md.jobqueue.settings, artigo2md.jobqueue.output\n"
        "cli.cmd_serve = lambda args: 0\n"
        "cli.main(['doctor'])\n"
        "cli.main(['serve', '--port', '1'])\n"
    )
    assert _loaded(body, "artigo2md.gateway") == set()


def test_the_api_never_imports_the_gateway_package():
    body = (
        "sys.path.insert(0, 'tests')\n"
        "import artigo2md.api.app as app_module\n"
        "from fake_store import FakeStore\n"
        "from pathlib import Path\n"
        "from artigo2md.api.settings import ApiSettings\n"
        "settings = ApiSettings.from_env({'ARTIGO2MD_API_APP_TOKEN': 'tok-do-app-ABCDEF0123456789',"
        " 'ARTIGO2MD_GATEWAY_ENGINE_KEY': 'chave-interna-0123456789-ABCDEF'}, Path('/nonexistent'))\n"
        "app = app_module.create_app(settings, store=FakeStore())\n"
    )
    assert _loaded(body, "artigo2md.gateway") == set()
    for path in sorted((ROOT / "src" / "artigo2md" / "api").rglob("*.py")):
        assert not any(_under(module, ("artigo2md.gateway",)) for module in _imports(path)), path
