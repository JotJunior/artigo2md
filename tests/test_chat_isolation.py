"""Isolamento de import do motor de conversas (chat-engine, tarefa 7.2.1; FR-026, US7 cenário 2, constitution I e II).

No padrão de `tests/test_llm_isolation.py`, `tests/test_api_isolation.py` e `tests/test_embedding_isolation.py`: cada
verificação roda num interpretador novo (`python -I`) e lê `sys.modules`, porque o do pytest já carregou de tudo.

- `api/chat/` não importa torch, sentence-transformers, transformers, huggingface_hub, docling nem pymupdf4llm;
- `artigo2md.llm` (e o `httpx`) só entram por importação tardia: montar a aplicação e atender as rotas que não geram
  texto não os carrega;
- `convert`, `serve`, `doctor` e `worker` nunca importam `artigo2md.api.chat` (nem a API).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHAT_DIR = ROOT / "src" / "artigo2md" / "api" / "chat"
CONVERSION_LIBRARIES = ("torch", "sentence_transformers", "transformers", "huggingface_hub", "docling", "pymupdf4llm",
                        "pymupdf", "pypdfium2", "markitdown")
CONVERSION_MODULES = ("artigo2md.router", "artigo2md.engines", "artigo2md.pdfscan", "artigo2md.worker",
                      "artigo2md.embedding.model_process", "artigo2md.embedding.download")


def _loaded(body: str, *watch: str) -> set[str]:
    """Módulos de `watch` (nome exato ou prefixo de pacote) presentes em `sys.modules` depois de `body`."""
    code = (
        "import sys, json\n"
        f"{body}\n"
        f"watch = {watch!r}\n"
        "print(json.dumps(sorted(m for m in sys.modules if any(m == w or m.startswith(w + '.') for w in watch))))\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True, cwd=ROOT,
                          timeout=180)
    return set(json.loads(done.stdout.strip().splitlines()[-1]))


def _chat_modules() -> list[str]:
    return sorted(f"artigo2md.api.chat.{path.stem}" for path in CHAT_DIR.glob("*.py") if path.stem != "__init__")


def test_the_chat_package_has_modules_to_check():
    assert {"artigo2md.api.chat.cycle", "artigo2md.api.chat.engine", "artigo2md.api.chat.tools"} <= set(_chat_modules())


def test_importing_every_chat_module_loads_no_conversion_or_model_library():
    body = "import importlib\n" + "".join(f"importlib.import_module({m!r})\n" for m in ["artigo2md.api.chat", *_chat_modules()])
    assert _loaded(body, *CONVERSION_LIBRARIES, *CONVERSION_MODULES) == set()


def test_building_the_engine_and_answering_with_a_fake_provider_loads_no_conversion_or_model_library():
    body = (
        "sys.path.insert(0, 'tests')\n"
        "import asyncio\n"
        "from fake_llm import FakeProvider\n"
        "from test_chat_read_tools import World\n"
        "from artigo2md.llm.types import TextDelta\n"
        "world = World()\n"
        "async def go():\n"
        "    conversation = await world.store.create_conversation(world.a.id, 't', 'full')\n"
        "    await world.services.chat.ask(conversation, 'Pergunta', provider=FakeProvider([[TextDelta('ok')]]),"
        " model='m')\n"
        "    await world.services.chat.wait(conversation.id, 10)\n"
        "asyncio.run(go())\n"
    )
    assert _loaded(body, *CONVERSION_LIBRARIES, *CONVERSION_MODULES) == set()


_APP_BODY = (
    "sys.path.insert(0, 'tests')\n"
    "import artigo2md.api.app as app_module\n"
    "from fake_store import FakeStore\n"
    "from pathlib import Path\n"
    "from artigo2md.api.settings import ApiSettings\n"
    "settings = ApiSettings.from_env({'ARTIGO2MD_API_APP_TOKEN': 'tok-do-app-ABCDEF0123456789'}, Path('/nonexistent'))\n"
    "app = app_module.create_app(settings, store=FakeStore())\n"
)
# Só tipos e erros (dataclasses, sem rede): o que o motor precisa para existir. Provedores, cofre, cliente HTTP e a
# fábrica ficam para a primeira pergunta de fato.
LIGHT_LLM_MODULES = {"artigo2md.llm", "artigo2md.llm.types", "artigo2md.llm.errors"}


def test_assembling_the_app_does_not_load_the_llm_layer_or_the_chat_engine_dependencies():
    """`artigo2md.llm` só é importado quando uma rota usa o motor (importação tardia, padrão de `routes/assistant.py`)."""
    assert _loaded(_APP_BODY, "artigo2md.llm", "httpx", *CONVERSION_LIBRARIES, *CONVERSION_MODULES) == set()


def test_serving_the_routes_that_do_not_generate_text_loads_only_the_light_llm_modules():
    """Criar, listar, ler, cancelar e apagar conversas: nenhum provedor, cofre ou fábrica de `artigo2md.llm` é importado
    (o `httpx` não entra pelo código do projeto; o `TestClient` do Starlette o carrega por conta própria, por isso ele
    não é observado aqui — o `httpx` do `artigo2md.llm` é coberto por `tests/test_llm_isolation.py`)."""
    body = _APP_BODY + (
        "from fastapi.testclient import TestClient\n"
        "auth = {'Authorization': 'Bearer tok-do-app-ABCDEF0123456789'}\n"
        "with TestClient(app, base_url='http://127.0.0.1') as client:\n"
        "    created = client.post('/v1/conversations', json={}, headers=auth)\n"
        "    assert created.status_code == 201, created.text\n"
        "    cid = created.json()['id']\n"
        "    assert client.get('/v1/conversations', headers=auth).status_code == 200\n"
        "    assert client.get(f'/v1/conversations/{cid}', headers=auth).status_code == 200\n"
        "    assert client.get(f'/v1/conversations/{cid}/messages', headers=auth).status_code == 200\n"
        "    assert client.post(f'/v1/conversations/{cid}/cancel', headers=auth).status_code == 200\n"
        "    assert client.delete(f'/v1/conversations/{cid}', headers=auth).status_code == 204\n"
    )
    loaded = _loaded(body, "artigo2md.llm", *CONVERSION_LIBRARIES, *CONVERSION_MODULES)
    assert loaded <= LIGHT_LLM_MODULES, sorted(loaded - LIGHT_LLM_MODULES)


def test_conversion_branches_never_import_the_chat_engine_or_the_api():
    """`convert`, `serve`, `doctor` e `worker`: nenhum deles carrega `artigo2md.api` (portanto nem `api.chat`)."""
    body = (
        "import artigo2md.cli as cli, artigo2md.router, artigo2md.pdfscan, artigo2md.engines, artigo2md.web\n"
        "import artigo2md.worker, artigo2md.jobqueue.service, artigo2md.jobqueue.settings, artigo2md.jobqueue.output\n"
        "cli.cmd_serve = lambda args: 0\n"
        "cli.main(['doctor'])\n"
        "cli.main(['serve', '--port', '1'])\n"
    )
    assert _loaded(body, "artigo2md.api", "artigo2md.llm", "httpx") == set()
