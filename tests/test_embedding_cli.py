"""Subcomando `artigo2md embed-worker` e `--download-models` (tarefa 6.6 de `document-index`; fecha a 3.3.4).

Nada aqui baixa pesos nem usa rede: o hub é um dublê injetado, o filho de inferência e o serviço são dublês e o guarda
de rede (`tests/network_guard.py`) falha o teste se qualquer conexão for tentada no caminho normal.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from network_guard import network_guard

from artigo2md import cli
from artigo2md.embedding import download
from artigo2md.embedding.model_registry import RegisteredFile, RegisteredModel
from artigo2md.embedding.service import ChildError

DEFAULT_ENDPOINT = "https://huggingface.co"


@pytest.fixture
def run_cli(capsys):
    def _run(*args):
        code = cli.main([str(a) for a in args])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return _run


@pytest.fixture
def embed_env(monkeypatch, tmp_path):
    """Ambiente limpo: sem credenciais herdadas, sem `stack/.env`, extra `embeddings` dado como instalado."""
    for var in ("RABBITMQ_DEFAULT_USER", "RABBITMQ_DEFAULT_PASS", "ARTIGO2MD_STACK_ENV"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_embed_extra_missing", lambda modules: False)
    return SimpleNamespace(monkeypatch=monkeypatch, tmp=tmp_path)


@pytest.fixture
def fakes(monkeypatch):
    """Dublês do filho e do serviço; registram o que o CLI passou a eles."""
    from artigo2md.embedding import model_process, service

    state = SimpleNamespace(exit_code=0, children=[], services=[], start_error=None, start_raises=None, order=[])

    class DummyChild:
        device = "mps"

        def __init__(self):
            state.children.append(self)
            self.calls = []

        def start(self, tick=None):
            self.calls.append("start")
            state.order.append("child.start")
            if state.start_raises:
                raise state.start_raises
            if state.start_error:
                raise state.start_error

        def kill(self):
            self.calls.append("kill")

        def shutdown(self):
            self.calls.append("shutdown")

    class DummyService:
        def __init__(self, settings, child):
            state.services.append((settings, child))

        def run(self):
            state.order.append("service.run")
            return state.exit_code

    monkeypatch.setattr(model_process, "ModelChild", DummyChild)
    monkeypatch.setattr(service, "EmbedService", DummyService)
    return state


# ── ajuda, extra ausente, opções inválidas (6.6.1) ───────────────────────────────────────────────────────────
def test_main_help_lists_the_embed_worker_subcommand(capsys):
    with pytest.raises(SystemExit) as info:
        cli.main(["--help"])
    assert info.value.code == 0
    assert "embed-worker" in capsys.readouterr().out


def test_embed_worker_help_documents_every_option_in_portuguese(capsys):
    with pytest.raises(SystemExit) as info:
        cli.main(["embed-worker", "--help"])
    assert info.value.code == 0
    out = " ".join(capsys.readouterr().out.split())  # a ajuda quebra linhas conforme a largura do terminal
    for option in ("--download-models", "--min-free-memory", "--retry-delay", "--max-attempts", "--test-scope"):
        assert option in out
    assert "único caminho que acessa a rede" in out and "uv sync --extra embeddings" in out
    assert "sem esta opção o worker usa só o cache local" in out


def test_without_the_embeddings_extra_exits_3_with_the_install_command(run_cli, monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # `import` passa a falhar; find_spec devolve None
    code, _out, err = run_cli("embed-worker")
    assert code == 3
    assert "O worker de embeddings precisa das dependências de indexação. Instale com: uv sync --extra embeddings" in err


def test_the_extra_check_does_not_import_the_heavy_libraries():
    code = (
        "import sys\n"
        "from artigo2md import cli\n"
        "cli._embed_extra_missing(('pika', 'psutil', 'sentence_transformers', 'huggingface_hub'))\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] in {'torch', 'sentence_transformers', 'transformers'}))\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


def test_download_models_without_the_hub_exits_3(run_cli, monkeypatch):
    monkeypatch.setitem(sys.modules, "huggingface_hub", None)
    code, _out, err = run_cli("embed-worker", "--download-models")
    assert code == 3 and "uv sync --extra embeddings" in err


@pytest.mark.parametrize("extra,fragment", [
    (["--retry-delay", "0"], "--retry-delay inválido"),
    (["--max-attempts", "0"], "--max-attempts inválido"),
    (["--min-free-memory", "-1"], "--min-free-memory inválido"),
    (["--test-scope", "ESCOPO INVÁLIDO!"], "--test-scope inválido"),
])
def test_invalid_options_exit_2_in_portuguese_without_starting_anything(run_cli, embed_env, fakes, extra, fragment):
    code, _out, err = run_cli("embed-worker", *extra)
    assert code == 2 and fragment in err
    assert fakes.children == [] and fakes.services == []


def test_non_numeric_value_is_refused_in_portuguese(embed_env, fakes, capsys):
    with pytest.raises(SystemExit) as info:
        cli.main(["embed-worker", "--max-attempts", "tres"])
    assert info.value.code == 2
    err = capsys.readouterr().err
    assert "erro:" in err and "deve ser um número inteiro" in err and "argumento --max-attempts" in err


def test_missing_credentials_exit_4_before_any_model_is_loaded(run_cli, embed_env, fakes):
    code, _out, err = run_cli("embed-worker")
    assert code == 4 and "Credenciais do RabbitMQ não encontradas" in err
    assert fakes.children == []  # nada pesado foi carregado antes de validar a configuração


# ── subida do worker (6.6.1) ─────────────────────────────────────────────────────────────────────────────────
def _credentials(env):
    env.monkeypatch.setenv("RABBITMQ_DEFAULT_USER", "usuario-teste")
    env.monkeypatch.setenv("RABBITMQ_DEFAULT_PASS", "senha-teste-secreta")


def test_defaults_come_from_the_embedding_settings_and_the_models_load_before_the_service_runs(
        run_cli, embed_env, fakes):
    from artigo2md.embedding import settings as embed_settings

    _credentials(embed_env)
    code, _out, err = run_cli("embed-worker")
    assert code == 0 and fakes.order == ["child.start", "service.run"]
    ((settings, child),) = fakes.services
    assert child is fakes.children[0]
    assert (settings.min_free_memory_mb, settings.retry_delay, settings.max_attempts, settings.test_scope) == (
        embed_settings.DEFAULT_MIN_FREE_MEMORY_MB, embed_settings.DEFAULT_RETRY_DELAY,
        embed_settings.DEFAULT_MAX_ATTEMPTS, None)
    assert settings.host == "127.0.0.1" and "mps" in err
    assert "senha-teste-secreta" not in err and "usuario-teste" not in err
    assert "RABBITMQ_DEFAULT_PASS" not in os.environ  # removida antes de qualquer processo filho


def test_options_reach_the_settings(run_cli, embed_env, fakes):
    _credentials(embed_env)
    code, *_ = run_cli("embed-worker", "--min-free-memory", "700", "--retry-delay", "5", "--max-attempts", "2",
                       "--test-scope", "abc123def456")
    assert code == 0
    ((settings, _child),) = fakes.services
    assert (settings.min_free_memory_mb, settings.retry_delay, settings.max_attempts, settings.test_scope) == (
        700, 5, 2, "abc123def456")


@pytest.mark.parametrize("service_code", [0, 4, 5])
def test_exit_code_of_the_service_is_returned(run_cli, embed_env, fakes, service_code):
    _credentials(embed_env)
    fakes.exit_code = service_code
    assert run_cli("embed-worker")[0] == service_code


def test_refusal_to_load_the_models_exits_1_with_the_reason_and_never_runs_the_service(run_cli, embed_env, fakes):
    _credentials(embed_env)
    fakes.start_error = ChildError("model_unavailable", "Os pesos do modelo X não estão no cache local.")
    code, _out, err = run_cli("embed-worker")
    assert code == 1 and "Os pesos do modelo X não estão no cache local." in err
    assert fakes.services == [] and "shutdown" in fakes.children[0].calls


def test_interrupt_while_loading_kills_the_child_and_exits_130(run_cli, embed_env, fakes):
    _credentials(embed_env)
    fakes.start_raises = KeyboardInterrupt()
    code, *_ = run_cli("embed-worker")
    assert code == 130 and fakes.services == [] and "kill" in fakes.children[0].calls


def test_unexpected_start_failure_is_reported_without_raw_text(run_cli, embed_env, fakes):
    _credentials(embed_env)
    fakes.start_raises = RuntimeError("texto bruto interno")
    code, _out, err = run_cli("embed-worker")
    assert code == 1 and "RuntimeError" in err and "texto bruto interno" not in err


def test_normal_path_opens_no_network_connection(run_cli, embed_env, fakes):
    _credentials(embed_env)
    with network_guard() as guard:
        code, *_ = run_cli("embed-worker")
    assert code == 0
    guard.assert_no_connection()


def test_the_download_option_never_starts_the_worker_and_needs_no_credentials(run_cli, embed_env, fakes, monkeypatch):
    called = []
    monkeypatch.setattr(download, "download_models", lambda **kw: called.append(kw) or 0)
    assert run_cli("embed-worker", "--download-models")[0] == 0
    assert called == [{}] and fakes.children == [] and fakes.services == []


# ── --download-models (6.6.2): hub falso, sem rede ────────────────────────────────────────────────────────────
def _registered(repo: str, content: bytes) -> RegisteredModel:
    return RegisteredModel(repo, "a" * 40, (
        RegisteredFile("model.safetensors", len(content), sha256=hashlib.sha256(content).hexdigest()),
        RegisteredFile("config.json", 2, git_blob_id=_blob(b"{}")),
    ))


def _blob(content: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest()


class FakeHub:
    """Dublê de `huggingface_hub`: grava os arquivos do registro numa pasta e registra cada chamada."""

    def __init__(self, tmp_path, models, *, endpoint=DEFAULT_ENDPOINT, error=None, tamper=False):
        self.tmp_path, self.models, self.error, self.tamper = tmp_path, {m.repo_id: m for m in models}, error, tamper
        self.constants = SimpleNamespace(ENDPOINT=endpoint)
        self.calls: list[tuple[str, dict]] = []

    def snapshot_download(self, repo_id, **kwargs):
        self.calls.append((repo_id, kwargs))
        if self.error is not None:
            raise self.error
        folder = self.tmp_path / repo_id.replace("/", "--")
        folder.mkdir(parents=True, exist_ok=True)
        content = b"pesos-" + repo_id.encode()
        (folder / "model.safetensors").write_bytes(content[::-1] if self.tamper else content)
        (folder / "config.json").write_bytes(b"{}")
        return str(folder)


@pytest.fixture
def registry(tmp_path):
    models = tuple(RegisteredModel(m.repo_id, m.revision, m.files)
                   for m in (_registered("org/embedder", b"pesos-org/embedder"),
                             _registered("org/reranker", b"pesos-org/reranker")))
    return models


def _download(tmp_path, registry, hub, environ=None, capsys=None):
    environ = {} if environ is None else environ
    code = download.download_models(environ=environ, import_module=lambda name: hub, models=registry,
                                    cache_dir=str(tmp_path / "cache"))
    out, err = capsys.readouterr() if capsys else ("", "")
    return code, environ, out, err


def test_download_fetches_each_model_at_the_pinned_revision_with_only_the_registered_files(tmp_path, registry, capsys):
    hub = FakeHub(tmp_path, registry)
    code, environ, out, err = _download(tmp_path, registry, hub, capsys=capsys)
    assert code == 0 and err == ""
    assert [repo for repo, _ in hub.calls] == ["org/embedder", "org/reranker"]
    for (_repo, kwargs), model in zip(hub.calls, registry):
        assert kwargs["revision"] == model.revision == "a" * 40
        assert kwargs["allow_patterns"] == ["model.safetensors", "config.json"]
        assert kwargs["endpoint"] == DEFAULT_ENDPOINT and kwargs["token"] is False
        assert kwargs["cache_dir"] == str(tmp_path / "cache")
    assert "2 arquivos conferidos contra o registro de integridade" in out
    assert "estão no cache local e conferidos" in out
    assert environ["HF_HUB_DISABLE_TELEMETRY"] == "1"


def test_download_refuses_a_non_default_hf_endpoint_before_importing_the_hub(tmp_path, registry, capsys):
    """3.3.4: `HF_ENDPOINT` diferente de https://huggingface.co é recusado no caminho de download."""
    def never(_name):
        raise AssertionError("o hub não pode ser importado com endpoint alterado")

    for endpoint in ("https://hub-alheio.example", "http://huggingface.co", "https://huggingface.co.evil.example",
                     "https://huggingface.co/outro"):
        code = download.download_models(environ={"HF_ENDPOINT": endpoint}, import_module=never, models=registry)
        out, err = capsys.readouterr()
        assert code == 2 and out == ""
        assert "HF_ENDPOINT aponta para um endereço diferente do padrão (https://huggingface.co)" in err
        assert endpoint not in err  # o valor recebido nunca é ecoado


@pytest.mark.parametrize("endpoint", ["https://huggingface.co", "https://huggingface.co/", ""])
def test_download_accepts_the_default_endpoint_spelled_in_the_environment(tmp_path, registry, endpoint):
    hub = FakeHub(tmp_path, registry)
    code, *_ = _download(tmp_path, registry, hub, environ={"HF_ENDPOINT": endpoint})
    assert code == 0


def test_download_refuses_when_the_hub_effective_endpoint_is_not_the_default(tmp_path, registry, capsys):
    hub = FakeHub(tmp_path, registry, endpoint="https://hub-alheio.example")  # p.ex. variável lida antes do import
    code, _env, _out, err = _download(tmp_path, registry, hub, capsys=capsys)
    assert code == 2 and "endereço diferente do padrão" in err and hub.calls == []


@pytest.mark.parametrize("variable", ["HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"])
def test_download_refuses_while_offline_mode_is_on(tmp_path, registry, capsys, variable):
    hub = FakeHub(tmp_path, registry)
    code, _env, _out, err = _download(tmp_path, registry, hub, environ={variable: "1"}, capsys=capsys)
    assert code == 2 and "modo offline" in err and hub.calls == []


@pytest.mark.parametrize("error,fragment,expected", [
    (ConnectionError("x"), "Sem acesso à internet", 1),
    (TimeoutError("x"), "Sem acesso à internet", 1),
    (OSError(28, "No space left on device"), "Espaço em disco insuficiente", 1),
    (KeyboardInterrupt(), "interrompido", 130),
    (RuntimeError("detalhe interno secreto"), "Não foi possível baixar os modelos de embeddings", 1),
])
def test_download_failures_have_fixed_messages_and_never_the_raw_text(tmp_path, registry, capsys, error, fragment,
                                                                      expected):
    hub = FakeHub(tmp_path, registry, error=error)
    code, _env, out, err = _download(tmp_path, registry, hub, capsys=capsys)
    assert code == expected and fragment in err and "secreto" not in err + out
    assert len(hub.calls) == 1  # para no primeiro modelo que falha


def test_download_whose_files_do_not_match_the_registry_fails_and_names_the_problem(tmp_path, registry, capsys):
    hub = FakeHub(tmp_path, registry, tamper=True)
    code, _env, out, err = _download(tmp_path, registry, hub, capsys=capsys)
    assert code == 1 and "não conferem com o registro de integridade" in err
    assert "model.safetensors" in err and "estão no cache local e conferidos" not in out


def test_download_with_the_real_registry_uses_the_pinned_revisions_of_both_models(tmp_path):
    from artigo2md.embedding import model_registry as reg

    class StopHub(FakeHub):
        def snapshot_download(self, repo_id, **kwargs):
            self.calls.append((repo_id, kwargs))
            raise ConnectionError("sem rede (teste)")

    for model in reg.MODELS:
        hub = StopHub(tmp_path, [])
        download.download_models(environ={}, import_module=lambda n: hub, models=(model,))
        (_repo, kwargs), = hub.calls
        assert kwargs["revision"] == model.revision and len(model.revision) == 40
        assert kwargs["allow_patterns"] == [f.name for f in model.files]
        assert all(name.endswith((".safetensors", ".json")) for name in kwargs["allow_patterns"])  # sem .bin/.pt


def test_download_module_opens_no_connection_when_the_hub_is_a_fake(tmp_path, registry):
    hub = FakeHub(tmp_path, registry)
    with network_guard() as guard:
        code, *_ = _download(tmp_path, registry, hub)
    assert code == 0
    guard.assert_no_connection()


def test_download_module_imports_nothing_heavy_in_a_fresh_interpreter():
    code = (
        "import sys\n"
        "import artigo2md.embedding.download\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] in "
        "{'torch','sentence_transformers','transformers','huggingface_hub','httpx','numpy'}))\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"
