"""Filho de inferência do `embed-worker` (tarefa 6.5 de `document-index`): modelo falso, nada é baixado.

Três camadas, nenhuma baixa pesos nem usa rede:

- função a função, em processo: ambiente, dispositivo, localização e conferência dos pesos, carregamento com
  bibliotecas falsas e a lógica de cada pedido (`ModelRuntime`);
- processo real `spawn` com carregadores falsos (`tests/fake_model_backend.py`): conversa pelo cano, queda do filho,
  prazo, recusa de inicialização e ambiente definido ANTES de qualquer import pesado;
- interpretador novo: as variáveis do hub valem porque são definidas antes do import (tarefa 3.3).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from artigo2md.embedding import contract, model_process as mp
from artigo2md.embedding.contract import Chunk, ModelRef, Passage
from artigo2md.embedding.model_registry import RegisteredFile, RegisteredModel
from artigo2md.embedding.service import ChildCrashed, ChildError

NONCE = "Zm9vYmFyYmF6cXV4MTIzNA"
SECRET = "TRECHO-CONFIDENCIAL-NAO-LOGAR"
CONFIG = mp.ChildConfig()
EMBEDDING = CONFIG.embedding_ref
RERANKER = CONFIG.reranker_ref


def _batch(texts=("um", "dois"), model: ModelRef = EMBEDDING) -> contract.IndexBatch:
    message = contract.build_index_batch(9, NONCE, 0, 1, model, [Chunk(i, t) for i, t in enumerate(texts)], 1)
    return contract.parse_index_batch(contract.encode(message, max_bytes=contract.MAX_INDEX_BATCH_BYTES))


def _query(text="consulta", model: ModelRef = EMBEDDING) -> contract.EmbedQuery:
    return contract.parse_embed_query(
        contract.encode(contract.build_embed_query(model, text), max_bytes=contract.MAX_RPC_REQUEST_BYTES))


def _rerank(query="consulta", texts=("a", "b"), model: ModelRef = RERANKER) -> contract.RerankRequest:
    message = contract.build_rerank(model, query, [Passage(10 + i, t) for i, t in enumerate(texts)])
    return contract.parse_rerank(contract.encode(message, max_bytes=contract.MAX_RPC_REQUEST_BYTES))


def _config(loader: str) -> mp.ChildConfig:
    return mp.ChildConfig(loader=f"fake_model_backend:{loader}")


def _unit_norm(vector) -> float:
    return sum(v * v for v in vector) ** 0.5


# ── 6.5.1 ambiente definido antes do import ──────────────────────────────────────────────────────────────────
def test_prepare_environment_sets_offline_telemetry_off_and_the_default_endpoint():
    environ = {"HF_ENDPOINT": "https://hub-alheio.example", "HF_HUB_OFFLINE": "0"}
    mp.prepare_environment(environ, modules={})
    assert environ == {
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
        "HF_ENDPOINT": "https://huggingface.co",
    }


@pytest.mark.parametrize("module", ["huggingface_hub", "torch", "sentence_transformers", "transformers"])
def test_prepare_environment_refuses_when_a_heavy_library_was_already_imported(module):
    environ: dict[str, str] = {}
    with pytest.raises(mp.StartupRefused) as raised:
        mp.prepare_environment(environ, modules={module: object()})
    assert raised.value.code == "model_unavailable" and "offline" in raised.value.reason
    assert environ == {}  # nada foi aplicado


@pytest.mark.skipif(importlib.util.find_spec("huggingface_hub") is None, reason="huggingface_hub não instalado")
def test_variables_defined_by_prepare_environment_are_effective_in_a_fresh_interpreter():
    code = (
        "import json, os\n"
        "from artigo2md.embedding import model_process\n"
        "model_process.prepare_environment()\n"
        "from huggingface_hub import constants\n"
        "print(json.dumps({'offline': constants.HF_HUB_OFFLINE, 'telemetry_off': constants.HF_HUB_DISABLE_TELEMETRY,"
        " 'endpoint': constants.ENDPOINT}))\n"
    )
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "SYSTEMROOT", "LANG"}}
    env["HF_ENDPOINT"] = "https://hub-alheio.example"  # tem de ser sobrescrito pelo padrão
    proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120,
                          check=False)
    assert proc.returncode == 0, proc.stderr[-400:]
    assert json.loads(proc.stdout.strip().splitlines()[-1]) == {
        "offline": True, "telemetry_off": True, "endpoint": "https://huggingface.co"}


def test_the_module_itself_imports_no_heavy_library_in_a_fresh_interpreter():
    code = (
        "import sys\n"
        "import artigo2md.embedding.model_process\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] in "
        "{'torch','sentence_transformers','transformers','huggingface_hub','numpy','docling','pymupdf4llm'}))\n"
    )
    proc = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=120, check=True)
    assert proc.stdout.strip() == "[]"


# ── 6.5.4 dispositivo ────────────────────────────────────────────────────────────────────────────────────────
def _torch(available):
    return SimpleNamespace(backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: available)))


def test_device_is_mps_when_available_without_warning():
    logs: list[str] = []
    assert mp.choose_device(_torch(True), logs.append) == "mps"
    assert logs == []


def test_device_falls_back_to_cpu_with_a_warning_in_portuguese():
    logs: list[str] = []
    assert mp.choose_device(_torch(False), logs.append) == "cpu"
    assert logs == [mp.MSG_NO_DEVICE_ACCELERATION] and "CPU" in logs[0]


def test_device_probe_that_raises_means_cpu():
    def broken():
        raise RuntimeError("sem backend")

    logs: list[str] = []
    torch = SimpleNamespace(backends=SimpleNamespace(mps=SimpleNamespace(is_available=broken)))
    assert mp.choose_device(torch, logs.append) == "cpu" and len(logs) == 1


# ── 6.5.2 / 6.5.3 pesos: localização, integridade e carregamento ─────────────────────────────────────────────
def _registered(repo: str, files: dict[str, bytes]) -> RegisteredModel:
    entries = tuple(
        RegisteredFile(name, len(content), sha256=hashlib.sha256(content).hexdigest())
        for name, content in files.items()
    )
    return RegisteredModel(repo, "r" * 40, entries)


class Cache:
    """Cache falso: uma pasta de snapshot por modelo, com um `model.safetensors` e um `config.json` pequenos."""

    def __init__(self, tmp_path: Path):
        self.root = tmp_path / "cache"
        self.files = {"model.safetensors": b"pesos-falsos", "config.json": b'{"x":1}'}
        self.embedding = _registered("org/embedder", self.files)
        self.reranker = _registered("org/reranker", self.files)
        self.config = mp.ChildConfig(embedding=self.embedding, reranker=self.reranker, cache_dir=str(self.root))
        self.requests: list[dict] = []
        for model in (self.embedding, self.reranker):
            folder = self.folder(model)
            folder.mkdir(parents=True)
            for name, content in self.files.items():
                (folder / name).write_bytes(content)

    def folder(self, model: RegisteredModel) -> Path:
        return self.root / model.repo_id.replace("/", "--") / "snapshots" / model.revision

    def download(self, repo_id, **kwargs):
        self.requests.append({"repo_id": repo_id, **kwargs})
        for model in (self.embedding, self.reranker):
            if model.repo_id == repo_id and self.folder(model).is_dir():
                return str(self.folder(model))
        raise FileNotFoundError("sem cache")  # o que o hub levantaria com `local_files_only` e sem o snapshot


def _libraries(*, raise_on=None, error=None):
    created: list[tuple[str, str, dict]] = []

    def factory(kind):
        def make(path, **kwargs):
            if raise_on == kind:
                raise error
            created.append((kind, path, kwargs))
            return SimpleNamespace(kind=kind)
        return make

    modules = {
        "huggingface_hub": SimpleNamespace(snapshot_download=None),
        "torch": _torch(True),
        "sentence_transformers": SimpleNamespace(SentenceTransformer=factory("embedder"),
                                                 CrossEncoder=factory("reranker")),
    }
    order: list[str] = []

    def import_module(name):
        order.append(name)
        return modules[name]

    return import_module, created, order


def test_snapshot_is_located_offline_at_the_pinned_revision_and_verified_before_loading(tmp_path):
    cache = Cache(tmp_path)
    import_module, created, order = _libraries()
    backend = mp.load_real_backend(cache.config, lambda m: None, import_module=import_module,
                                   snapshot_download=cache.download)
    assert [r["repo_id"] for r in cache.requests] == ["org/embedder", "org/reranker"]
    assert all(r["revision"] == "r" * 40 and r["local_files_only"] is True for r in cache.requests)
    assert all(r["cache_dir"] == str(cache.root) for r in cache.requests)
    assert order == ["huggingface_hub", "torch", "sentence_transformers"]
    assert backend.device == "mps"
    assert [(kind, path) for kind, path, _ in created] == [
        ("embedder", str(cache.folder(cache.embedding))), ("reranker", str(cache.folder(cache.reranker)))]


def test_snapshot_lookup_passes_the_registered_files_as_allow_patterns(tmp_path):
    """Observado com o hub real (1.33.0): sem `allow_patterns`, um snapshot só com os arquivos do registro é
    recusado com `IncompleteSnapshotError`; o filtro tem de ser o mesmo do download."""
    cache = Cache(tmp_path)
    import_module, _created, _ = _libraries()
    mp.load_real_backend(cache.config, lambda m: None, import_module=import_module, snapshot_download=cache.download)
    expected = sorted(cache.files)
    assert [sorted(r["allow_patterns"]) for r in cache.requests] == [expected, expected]


def test_models_are_loaded_with_trust_remote_code_explicitly_false(tmp_path):
    cache = Cache(tmp_path)
    import_module, created, _ = _libraries()
    mp.load_real_backend(cache.config, lambda m: None, import_module=import_module, snapshot_download=cache.download)
    assert [kwargs for _k, _p, kwargs in created] == [
        {"device": "mps", "trust_remote_code": False}, {"device": "mps", "trust_remote_code": False}]
    assert all(kwargs["trust_remote_code"] is False for _k, _p, kwargs in created)


def test_load_that_demands_remote_code_refuses_to_start_in_portuguese(tmp_path):
    cache = Cache(tmp_path)
    error = ValueError("Loading this model requires you to execute code ... set `trust_remote_code=True` ...")
    import_module, _created, _ = _libraries(raise_on="embedder", error=error)
    with pytest.raises(mp.StartupRefused) as raised:
        mp.load_real_backend(cache.config, lambda m: None, import_module=import_module,
                             snapshot_download=cache.download)
    assert raised.value.code == "model_unavailable"
    assert "código remoto" in raised.value.reason and "org/embedder" in raised.value.reason
    assert "execute code" not in raised.value.reason  # o texto da biblioteca nunca é repassado


def test_other_load_failure_names_only_the_exception_type(tmp_path):
    cache = Cache(tmp_path)
    import_module, _created, _ = _libraries(raise_on="reranker", error=RuntimeError("detalhe interno secreto"))
    with pytest.raises(mp.StartupRefused) as raised:
        mp.load_real_backend(cache.config, lambda m: None, import_module=import_module,
                             snapshot_download=cache.download)
    assert raised.value.code == "model_unavailable" and "RuntimeError" in raised.value.reason
    assert "secreto" not in raised.value.reason


def test_missing_weights_refuse_to_start_with_model_unavailable_and_how_to_download(tmp_path):
    cache = Cache(tmp_path)
    for name in cache.files:
        (cache.folder(cache.embedding) / name).unlink()
    cache.folder(cache.embedding).rmdir()
    import_module, created, _ = _libraries()
    with pytest.raises(mp.StartupRefused) as raised:
        mp.load_real_backend(cache.config, lambda m: None, import_module=import_module,
                             snapshot_download=cache.download)
    assert raised.value.code == "model_unavailable"
    assert "não estão no cache local" in raised.value.reason and "--download-models" in raised.value.reason
    assert created == []  # nada foi carregado


def test_incomplete_snapshot_with_a_missing_file_refuses_to_start(tmp_path):
    cache = Cache(tmp_path)
    (cache.folder(cache.reranker) / "config.json").unlink()
    import_module, created, _ = _libraries()
    with pytest.raises(mp.StartupRefused) as raised:
        mp.load_real_backend(cache.config, lambda m: None, import_module=import_module,
                             snapshot_download=cache.download)
    assert "ausente: config.json" in raised.value.reason and created == []


def test_tampered_weights_refuse_to_start_before_anything_is_loaded(tmp_path):
    cache = Cache(tmp_path)
    (cache.folder(cache.embedding) / "model.safetensors").write_bytes(b"pesos-falsoX")  # mesmo tamanho (12 bytes), conteúdo diferente
    import_module, created, order = _libraries()
    with pytest.raises(mp.StartupRefused) as raised:
        mp.load_real_backend(cache.config, lambda m: None, import_module=import_module,
                             snapshot_download=cache.download)
    assert raised.value.code == "model_unavailable"
    assert "adulterado ou corrompido" in raised.value.reason and "model.safetensors" in raised.value.reason
    assert created == [] and "torch" not in order and "sentence_transformers" not in order


def test_weights_in_another_format_refuse_to_start(tmp_path):
    cache = Cache(tmp_path)
    (cache.folder(cache.reranker) / "pytorch_model.bin").write_bytes(b"x")
    import_module, created, _ = _libraries()
    with pytest.raises(mp.StartupRefused) as raised:
        mp.load_real_backend(cache.config, lambda m: None, import_module=import_module,
                             snapshot_download=cache.download)
    assert "Formato de pesos não aceito" in raised.value.reason and created == []


def test_the_real_adapter_asks_for_normalized_embeddings_and_returns_plain_floats():
    calls: list[dict] = []

    class Encoder:
        def encode(self, texts, **kwargs):
            calls.append(kwargs)
            return [[3.0, 4.0] for _ in texts]

    class Cross:
        def predict(self, pairs, **kwargs):
            calls.append({"pairs": pairs, **kwargs})
            return [0.9, 0.1]

    backend = mp._SentenceTransformersBackend(Encoder(), Cross(), "cpu")
    assert backend.embed(["a", "b"]) == [[3.0, 4.0], [3.0, 4.0]]
    assert calls[0]["normalize_embeddings"] is True
    assert backend.rerank("q", ["x", "y"]) == [0.9, 0.1]
    assert calls[1]["pairs"] == [("q", "x"), ("q", "y")]


def test_config_refs_use_the_registry_pinned_revisions_and_768_dimensions():
    from artigo2md.embedding import model_registry as reg

    assert EMBEDDING == ModelRef(reg.EMBEDDING_MODEL.repo_id, reg.EMBEDDING_MODEL.revision, 768)
    assert RERANKER == ModelRef(reg.RERANKER_MODEL.repo_id, reg.RERANKER_MODEL.revision)
    assert mp.EMBEDDING_DIMENSION == 768


# ── 6.5.4 / 6.5.5 lógica de cada pedido (ModelRuntime, em processo) ──────────────────────────────────────────
class _Backend:
    device = "fake"

    def __init__(self, dimension=768, vectors=None, scores=None):
        self.dimension, self._vectors, self._scores = dimension, vectors, scores

    def embed(self, texts):
        if self._vectors is not None:
            return self._vectors(texts)
        return [[1.0] + [0.0] * (self.dimension - 1) for _ in texts]

    def rerank(self, query, passages):
        return self._scores(passages) if self._scores else [0.5] * len(passages)


def _runtime(backend=None):
    ticks = iter([10.0, 12.5])
    return mp.ModelRuntime(backend or _Backend(), EMBEDDING, RERANKER, clock=lambda: next(ticks))


def _ref(model: ModelRef):
    return (model.name, model.revision, model.dimension)


def test_batch_returns_the_loaded_model_one_768_vector_per_chunk_and_the_elapsed_seconds():
    ref, vectors, seconds = _runtime().batch([(4, "a"), (2, "b")], _ref(EMBEDDING))
    assert ref == _ref(EMBEDDING)
    assert [o for o, _v in vectors] == [4, 2] and all(len(v) == 768 for _o, v in vectors)
    assert all(abs(_unit_norm(v) - 1.0) < 1e-6 for _o, v in vectors)
    assert seconds == 2.5


@pytest.mark.parametrize("requested", [
    ("outro/modelo", EMBEDDING.revision, 768),
    (EMBEDDING.name, "0" * 40, 768),
    (EMBEDDING.name, EMBEDDING.revision, 512),
    (EMBEDDING.name, EMBEDDING.revision, None),
])
def test_request_for_another_model_name_revision_or_dimension_is_model_mismatch(requested):
    runtime = _runtime()
    for call in (lambda: runtime.batch([(0, "a")], requested), lambda: runtime.query("q", requested)):
        with pytest.raises(ChildError) as raised:
            call()
        assert raised.value.code == "model_mismatch"


def test_model_that_generates_another_dimension_than_requested_is_model_mismatch():
    runtime = _runtime(_Backend(vectors=lambda texts: [[0.5] * 512 for _ in texts]))
    with pytest.raises(ChildError) as raised:
        runtime.batch([(0, "a")], _ref(EMBEDDING))
    assert raised.value.code == "model_mismatch"


@pytest.mark.parametrize("bad", [
    lambda texts: [[float("nan")] + [0.0] * 767 for _ in texts],
    lambda texts: [[float("inf")] + [0.0] * 767 for _ in texts],
    lambda texts: [[1.0] + [0.0] * 767],  # um vetor a menos que os textos (com 2 textos)
    lambda texts: "não é lista",
    lambda texts: [["x"] * 768 for _ in texts],
])
def test_malformed_backend_output_is_inference_failed(bad):
    with pytest.raises(ChildError) as raised:
        _runtime(_Backend(vectors=bad)).batch([(0, "a"), (1, "b")], _ref(EMBEDDING))
    assert raised.value.code == "inference_failed"


def test_query_returns_one_vector_of_the_requested_dimension():
    ref, values = _runtime().query("pergunta", _ref(EMBEDDING))
    assert ref == _ref(EMBEDDING) and len(values) == 768


def test_rerank_returns_a_score_per_passage_id_and_the_reranker_ref():
    runtime = _runtime(_Backend(scores=lambda passages: [0.1, 0.9]))
    ref, scores = runtime.rerank("q", [(7, "a"), (3, "b")], _ref(RERANKER))
    assert ref == _ref(RERANKER) and scores == [(7, 0.1), (3, 0.9)]


def test_rerank_for_another_reranker_is_model_mismatch_and_ignores_dimension():
    runtime = _runtime()
    with pytest.raises(ChildError) as raised:
        runtime.rerank("q", [(1, "a")], ("outro/reordenador", RERANKER.revision, None))
    assert raised.value.code == "model_mismatch"
    runtime.rerank("q", [(1, "a")], (RERANKER.name, RERANKER.revision, 123))  # dimensão não conta no reordenador


@pytest.mark.parametrize("scores", [lambda p: [0.5], lambda p: [float("nan")] * len(p), lambda p: "x"])
def test_malformed_rerank_scores_are_inference_failed(scores):
    with pytest.raises(ChildError) as raised:
        _runtime(_Backend(scores=scores)).rerank("q", [(1, "a"), (2, "b")], _ref(RERANKER))
    assert raised.value.code == "inference_failed"


# ── processo real `spawn` com carregador falso ───────────────────────────────────────────────────────────────
@pytest.fixture
def make_child():
    made: list[mp.ModelChild] = []
    logs: list[str] = []

    def factory(loader: str, **kwargs) -> mp.ModelChild:
        child = mp.ModelChild(_config(loader), log=logs.append, **kwargs)
        made.append(child)
        return child

    factory.logs = logs  # type: ignore[attr-defined]
    yield factory
    for child in made:
        child.kill()
        child.shutdown()


def _noop() -> None:
    return None


def test_real_child_serves_batch_query_and_rerank_through_the_pipe(make_child):
    child = make_child("load_fake")
    assert child.alive is False
    ref, vectors, seconds = child.run_batch(_batch(("um", "dois")), _noop)
    assert child.alive is True and child.device == "fake"
    assert ref == EMBEDDING and [o for o, _v in vectors] == [0, 1]
    assert len(vectors[0][1]) == 768 and abs(_unit_norm(vectors[0][1]) - 1.0) < 1e-6 and seconds >= 0
    qref, values = child.embed_query(_query("um"), _noop)
    assert qref == EMBEDDING and values == vectors[0][1]  # mesmo texto, mesmo vetor, mesmo processo
    rref, scores = child.rerank(_rerank("um", ("um", "dois")), _noop)
    assert rref == RERANKER and [i for i, _s in scores] == [10, 11]
    assert scores[0][1] > scores[1][1]  # o trecho igual à consulta pontua acima do outro
    assert make_child.logs == ["carregador falso em uso"]  # o log do filho chega ao pai


def test_models_are_loaded_once_and_the_same_process_serves_every_request(make_child):
    child = make_child("load_fake")
    child.run_batch(_batch(), _noop)
    pid = child._proc.pid
    child.embed_query(_query(), _noop)
    child.rerank(_rerank(), _noop)
    assert child._proc.pid == pid and make_child.logs.count("carregador falso em uso") == 1


def test_child_defines_the_offline_environment_before_the_loader_imports_anything(make_child, monkeypatch):
    monkeypatch.setenv("HF_ENDPOINT", "https://hub-alheio.example")
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    child = make_child("load_env_probe")
    child.run_batch(_batch(), _noop)
    seen = json.loads(child.device)
    assert seen == {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
                    "HF_ENDPOINT": "https://huggingface.co", "heavy_modules": []}


def test_request_for_another_model_reaches_the_service_as_model_mismatch(make_child):
    child = make_child("load_fake")
    with pytest.raises(ChildError) as raised:
        child.run_batch(_batch(model=ModelRef("outro/modelo", EMBEDDING.revision, 768)), _noop)
    assert raised.value.code == "model_mismatch" and child.alive  # o filho segue vivo para os próximos pedidos
    child.run_batch(_batch(), _noop)


def test_wrong_dimension_from_the_model_reaches_the_service_as_model_mismatch(make_child):
    child = make_child("load_wrong_dimension")
    with pytest.raises(ChildError) as raised:
        child.run_batch(_batch(), _noop)
    assert raised.value.code == "model_mismatch"


def test_non_finite_output_is_inference_failed(make_child):
    child = make_child("load_not_finite")
    with pytest.raises(ChildError) as raised:
        child.run_batch(_batch(), _noop)
    assert raised.value.code == "inference_failed"


def test_inference_exception_text_never_leaves_the_child(make_child):
    child = make_child("load_exploding")
    with pytest.raises(ChildError) as raised:
        child.run_batch(_batch((SECRET,)), _noop)
    assert raised.value.code == "inference_failed" and raised.value.reason == "RuntimeError"
    with pytest.raises(ChildError) as raised:
        child.rerank(_rerank(SECRET), _noop)
    assert raised.value.code == "inference_failed" and SECRET not in raised.value.reason
    assert all(SECRET not in line for line in make_child.logs) and make_child.logs  # só o nome do tipo foi logado


def test_startup_refusal_becomes_model_unavailable_and_the_next_request_tries_again(make_child):
    child = make_child("load_refused")
    for _ in range(2):  # depois de baixar os pesos basta o pedido seguinte; aqui continua recusando
        with pytest.raises(ChildError) as raised:
            child.run_batch(_batch(), _noop)
        assert raised.value.code == "model_unavailable" and "Pesos ausentes" in raised.value.reason
        assert child.alive is False
    assert make_child.logs == ["Pesos ausentes (cenário de teste)."] * 2


def test_unexpected_loader_exception_is_model_unavailable_without_its_text(make_child):
    child = make_child("load_broken")
    with pytest.raises(ChildError) as raised:
        child.start()
    assert raised.value.code == "model_unavailable" and "RuntimeError" in raised.value.reason
    assert "interno" not in raised.value.reason and all("interno" not in line for line in make_child.logs)


def test_start_loads_the_models_ahead_of_the_first_request(make_child):
    child = make_child("load_fake")
    child.start()
    assert child.alive and child.device == "fake"
    pid = child._proc.pid
    child.run_batch(_batch(), _noop)
    assert child._proc.pid == pid


def test_child_death_during_a_request_is_child_crashed_and_the_next_request_restarts(make_child):
    child = make_child("load_crashing")
    first = child.run_batch(_batch(), _noop)
    pid = child._proc.pid
    with pytest.raises(ChildCrashed):
        child.run_batch(_batch(("morra",)), _noop)
    assert child.alive is False
    again = child.run_batch(_batch(), _noop)
    assert child._proc.pid != pid and again[1] == first[1]


def test_tick_is_called_while_waiting_and_a_tick_that_raises_kills_the_child(make_child, monkeypatch):
    monkeypatch.setattr(mp, "TICK_INTERVAL", 0.05)
    child = make_child("load_slow")
    ticks: list[int] = []

    def tick():
        ticks.append(1)
        if len(ticks) >= 3:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        child.run_batch(_batch(("lento",)), tick)
    assert len(ticks) == 3 and child.alive is False  # o filho não fica com resposta velha no cano


def test_request_timeout_kills_the_child_and_is_a_retryable_inference_failure(make_child, monkeypatch):
    monkeypatch.setattr(mp, "TICK_INTERVAL", 0.05)
    child = make_child("load_slow", request_timeout=0.3)
    child.start()
    with pytest.raises(ChildError) as raised:
        child.run_batch(_batch(("lento",)), _noop)
    assert raised.value.code == "inference_failed" and child.alive is False


def test_kill_and_shutdown_are_idempotent(make_child):
    child = make_child("load_fake")
    child.kill()
    child.shutdown()
    child.start()
    child.kill()
    assert child.alive is False
    child.shutdown()
    child.shutdown()


def test_default_child_is_the_real_main_and_the_default_loader_is_the_real_one():
    assert mp.ModelChild().target is mp.child_main
    assert mp.resolve_loader(None) is mp.load_real_backend
