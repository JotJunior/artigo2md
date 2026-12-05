"""Processo filho de inferência do `embed-worker` e o lado do pai que o conduz (tarefa 6.5 de `document-index`).

Dois lados no mesmo módulo, e NENHUM dos dois importa `torch`, `sentence_transformers`, `transformers` nem
`huggingface_hub` no nível do módulo: importar este arquivo é barato. Só o filho `spawn`, e só dentro de
`load_real_backend`, importa as bibliotecas pesadas, depois de `prepare_environment`.

- Lado do pai: `ModelChild` implementa a interface `InferenceChild` de `service.py` (`run_batch`, `embed_query`,
  `rerank`, `alive`, `kill`, `shutdown`) sobre um processo `spawn` e um cano, no padrão de `worker.ConversionWorker`
  (espera sempre limitada, `tick` a cada `TICK_INTERVAL`, morte do filho percebida mesmo com o cano aberto).
- Lado do filho: `child_main` carrega os dois modelos UMA vez e atende os pedidos; a lógica de cada pedido está em
  `ModelRuntime`, que não sabe de processo nem de cano (testável em processo, com um backend falso).

## Garantias (FR-005, FR-007, FR-008, FR-038, FR-039)

- Antes de importar o hub, o filho define telemetria desligada, modo offline e o endpoint padrão do Hugging Face
  (`prepare_environment`; o hub lê as três variáveis NO IMPORT — research.md Decision 7, tarefa 3.3). O worker nunca
  baixa nada: só lê o cache local. O download é do comando explícito `embed-worker --download-models`.
- Os pesos são localizados por `snapshot_download(..., local_files_only=True)` na revisão fixada e conferidos por
  `model_registry.verify_snapshot` ANTES de carregar (ausentes, de tamanho ou resumo diferente, ou em outro formato
  que não `safetensors` ⇒ o filho recusa iniciar, com mensagem em português e o código `model_unavailable`).
- `trust_remote_code=False` explícito. Se o carregamento exigir código remoto, o filho recusa iniciar.
- Dispositivo: `mps` se `torch.backends.mps.is_available()`, senão `cpu` com aviso no log.
- Cada pedido é conferido contra os modelos carregados: nome e revisão (e a dimensão, nos vetores) diferentes do
  pedido ⇒ `model_mismatch`. Os vetores saem com `normalize_embeddings=True`.
- O texto de trecho ou de consulta NUNCA vai a log nem a mensagem de erro: do filho só saem códigos estáveis e o
  nome do tipo da exceção.

## Decisões desta tarefa que os artefatos deixavam em aberto

- Os modelos são carregados no PRIMEIRO pedido (ou em `ModelChild.start`, que o CLI chama ao subir o worker para
  recusar iniciar sem pesos). Depois de uma falha de inicialização o filho encerra e o pedido seguinte tenta de novo
  (assim, baixar os pesos com o worker no ar basta, sem reiniciá-lo).
- Falha de inicialização usa o código `model_unavailable` (o único do contrato que significa "sem modelo utilizável"),
  inclusive para pesos adulterados e código remoto exigido; o `reason` em português vai ao log do pai, nunca à API.
- `request_timeout` é opcional e sem valor padrão (`None` = sem limite): não há medição que sustente um número.
"""
from __future__ import annotations

import importlib
import math
import multiprocessing as mp
import os
import signal
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from . import contract
from .contract import ModelRef
from .model_registry import EMBEDDING_MODEL, RERANKER_MODEL, ModelIntegrityError, RegisteredModel, verify_snapshot
from .service import ChildCrashed, ChildError, default_log

EMBEDDING_DIMENSION = 768  # dimensão completa do modelo escolhido (research.md Decision 7)
DEFAULT_HF_ENDPOINT = "https://huggingface.co"  # constants.py:67 do huggingface_hub 1.33.0 (tarefa 3.3)
TICK_INTERVAL = 0.5  # segundos entre chamadas de `tick` enquanto se espera o filho (mesmo valor de worker.py)

# Variáveis lidas pelo hub NO IMPORT (tarefa 3.3): `HF_HUB_OFFLINE` (ou `TRANSFORMERS_OFFLINE`),
# `HF_HUB_DISABLE_TELEMETRY` e `HF_ENDPOINT`.
OFFLINE_ENVIRONMENT = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "HF_ENDPOINT": DEFAULT_HF_ENDPOINT,
}
HEAVY_MODULES = ("huggingface_hub", "sentence_transformers", "torch", "transformers")

MSG_ENVIRONMENT_TOO_LATE = (
    "As bibliotecas de modelos já tinham sido importadas antes de a configuração offline ser aplicada; "
    "o processo de inferência se recusa a continuar."
)
MSG_WEIGHTS_MISSING = (
    "Os pesos do modelo {repo} não estão no cache local. Baixe-os com `artigo2md embed-worker --download-models`."
)
MSG_REMOTE_CODE = (
    "O modelo {repo} exige executar código remoto (trust_remote_code), o que não é permitido; "
    "o worker de embeddings se recusa a iniciar."
)
MSG_LOAD_FAILED = "Não foi possível carregar o modelo {repo} ({kind}). Confira a instalação com `uv sync --extra embeddings`."
MSG_NO_DEVICE_ACCELERATION = "GPU Apple (MPS) indisponível: os modelos de embeddings rodam na CPU, mais devagar."
MSG_BAD_BACKEND = "O processo de inferência devolveu um resultado fora do esperado."


class StartupRefused(Exception):
    """O filho não pode iniciar. `code` é um código estável do contrato; `reason` está em português, sem trecho."""

    def __init__(self, code: str, reason: str):
        super().__init__(code)
        self.code = code
        self.reason = reason


# ── ambiente e dispositivo ───────────────────────────────────────────────────────────────────────────────
def prepare_environment(environ: dict[str, str] | None = None, modules: Any = None) -> None:
    """Define telemetria desligada, modo offline e endpoint padrão ANTES de qualquer import do hub.

    Se uma biblioteca pesada já estiver importada, as variáveis não teriam efeito (o hub as lê no import): nesse caso
    levanta `StartupRefused` em vez de seguir com um modo offline que só parece ligado.
    """
    import sys

    loaded = sys.modules if modules is None else modules
    if any(name in loaded for name in HEAVY_MODULES):
        raise StartupRefused("model_unavailable", MSG_ENVIRONMENT_TOO_LATE)
    target = os.environ if environ is None else environ
    target.update(OFFLINE_ENVIRONMENT)


def choose_device(torch_module: Any, log: Callable[[str], None]) -> str:
    """`mps` quando disponível, senão `cpu` com aviso no log (o worker funciona sem GPU)."""
    try:
        if torch_module.backends.mps.is_available():
            return "mps"
    except Exception:  # noqa: BLE001 - qualquer falha de sondagem do backend = sem MPS
        pass
    log(MSG_NO_DEVICE_ACCELERATION)
    return "cpu"


# ── backend (a parte que fala com as bibliotecas de modelo) ──────────────────────────────────────────────────
class Backend(Protocol):
    device: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def rerank(self, query: str, passages: list[str]) -> list[float]: ...


@dataclass(frozen=True)
class ChildConfig:
    """Tudo o que o filho precisa, só com tipos simples (vai pelo `spawn`)."""

    embedding: RegisteredModel = EMBEDDING_MODEL
    reranker: RegisteredModel = RERANKER_MODEL
    dimension: int = EMBEDDING_DIMENSION
    cache_dir: str | None = None  # `None` = o cache padrão do hub
    loader: str | None = None  # "módulo:função" que devolve um `Backend`; `None` = `load_real_backend` (só testes)

    @property
    def embedding_ref(self) -> ModelRef:
        return ModelRef(self.embedding.repo_id, self.embedding.revision, self.dimension)

    @property
    def reranker_ref(self) -> ModelRef:
        return ModelRef(self.reranker.repo_id, self.reranker.revision)


class _SentenceTransformersBackend:
    """Adaptador fino sobre `SentenceTransformer` e `CrossEncoder` (já carregados)."""

    def __init__(self, embedder: Any, reranker: Any, device: str):
        self._embedder = embedder
        self._reranker = reranker
        self.device = device

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = self._embedder.encode(
            texts, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False
        )
        return [[float(v) for v in row] for row in out]

    def rerank(self, query: str, passages: list[str]) -> list[float]:
        scores = self._reranker.predict([(query, passage) for passage in passages], show_progress_bar=False)
        return [float(s) for s in scores]


def _snapshot_dir(model: RegisteredModel, config: ChildConfig, snapshot_download: Callable[..., str]) -> Path:
    try:
        # `allow_patterns` com os arquivos do registro: o `huggingface_hub` 1.33 recusa (IncompleteSnapshotError) um
        # snapshot parcial quando o filtro não é informado, e o download só traz os arquivos do registro.
        path = snapshot_download(
            model.repo_id,
            revision=model.revision,
            cache_dir=config.cache_dir,
            local_files_only=True,
            allow_patterns=[entry.name for entry in model.files],
        )
    except Exception:  # noqa: BLE001 - qualquer falha de leitura local (ausente, incompleto) = pesos ausentes
        raise StartupRefused("model_unavailable", MSG_WEIGHTS_MISSING.format(repo=model.repo_id)) from None
    folder = Path(path)
    if not folder.is_dir():
        raise StartupRefused("model_unavailable", MSG_WEIGHTS_MISSING.format(repo=model.repo_id))
    return folder


def _is_remote_code_refusal(exc: BaseException) -> bool:
    # O `transformers` recusa código remoto com `ValueError` que cita a opção `trust_remote_code`.
    return isinstance(exc, ValueError) and "trust_remote_code" in str(exc)


def load_real_backend(
    config: ChildConfig,
    log: Callable[[str], None],
    *,
    import_module: Callable[[str], Any] = importlib.import_module,
    snapshot_download: Callable[..., str] | None = None,
) -> Backend:
    """Localiza e confere os pesos, escolhe o dispositivo e carrega os dois modelos (só roda no filho).

    `prepare_environment` já tem de ter rodado: nada pesado é importado antes dele.
    """
    hub = import_module("huggingface_hub")
    download = snapshot_download or hub.snapshot_download
    folders: dict[str, Path] = {}
    for model in (config.embedding, config.reranker):
        folder = _snapshot_dir(model, config, download)
        try:
            verify_snapshot(model, folder)
        except ModelIntegrityError as exc:
            raise StartupRefused("model_unavailable", str(exc)) from None
        folders[model.repo_id] = folder
    torch_module = import_module("torch")
    device = choose_device(torch_module, log)
    library = import_module("sentence_transformers")
    loaded: list[Any] = []
    for model, factory in ((config.embedding, library.SentenceTransformer), (config.reranker, library.CrossEncoder)):
        try:
            loaded.append(factory(str(folders[model.repo_id]), device=device, trust_remote_code=False))
        except Exception as exc:  # noqa: BLE001 - nunca repassa o texto da exceção
            if _is_remote_code_refusal(exc):
                raise StartupRefused("model_unavailable", MSG_REMOTE_CODE.format(repo=model.repo_id)) from None
            raise StartupRefused(
                "model_unavailable", MSG_LOAD_FAILED.format(repo=model.repo_id, kind=type(exc).__name__)
            ) from None
    return _SentenceTransformersBackend(loaded[0], loaded[1], device)


def resolve_loader(path: str | None) -> Callable[..., Backend]:
    """`None` = o carregador real; "módulo:função" = carregador de teste (nunca vem de entrada do usuário)."""
    if path is None:
        return load_real_backend
    module_name, _, attribute = path.partition(":")
    return getattr(importlib.import_module(module_name), attribute)


# ── lógica de cada pedido (sem processo, sem cano) ───────────────────────────────────────────────────────
def _ref_tuple(ref: ModelRef) -> tuple[str, str, int | None]:
    return (ref.name, ref.revision, ref.dimension)


class ModelRuntime:
    """Atende lote, consulta e reordenação sobre um `Backend`, conferindo o modelo e a dimensão do pedido."""

    def __init__(self, backend: Backend, embedding: ModelRef, reranker: ModelRef,
                 clock: Callable[[], float] = time.monotonic):
        self.backend = backend
        self.embedding = embedding
        self.reranker = reranker
        self._clock = clock

    def _check_embedding(self, requested: tuple[str, str, int | None]) -> None:
        if requested != _ref_tuple(self.embedding):
            raise ChildError("model_mismatch")

    def _vectors(self, texts: list[str]) -> list[list[float]]:
        vectors = self.backend.embed(texts)
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise ChildError("inference_failed")
        for vector in vectors:
            if not isinstance(vector, (list, tuple)) or any(
                not isinstance(v, (int, float)) or not math.isfinite(v) for v in vector
            ):
                raise ChildError("inference_failed")
            if len(vector) != self.embedding.dimension:  # o modelo gera outra dimensão que a pedida
                raise ChildError("model_mismatch")
        return vectors

    def batch(self, items: list[tuple[int, str]], requested: tuple[str, str, int | None]):
        self._check_embedding(requested)
        started = self._clock()
        vectors = self._vectors([text for _ordinal, text in items])
        seconds = max(0.0, self._clock() - started)
        return _ref_tuple(self.embedding), [(o, list(v)) for (o, _t), v in zip(items, vectors)], seconds

    def query(self, text: str, requested: tuple[str, str, int | None]):
        self._check_embedding(requested)
        return _ref_tuple(self.embedding), list(self._vectors([text])[0])

    def rerank(self, query: str, passages: list[tuple[int, str]], requested: tuple[str, str, int | None]):
        if requested[:2] != (self.reranker.name, self.reranker.revision):
            raise ChildError("model_mismatch")
        scores = self.backend.rerank(query, [text for _id, text in passages])
        if not isinstance(scores, list) or len(scores) != len(passages) or any(
            not isinstance(s, (int, float)) or not math.isfinite(s) for s in scores
        ):
            raise ChildError("inference_failed")
        return _ref_tuple(self.reranker), [(i, float(s)) for (i, _t), s in zip(passages, scores)]


def build_runtime(config: ChildConfig, log: Callable[[str], None]) -> ModelRuntime:
    backend = resolve_loader(config.loader)(config, log)
    return ModelRuntime(backend, config.embedding_ref, config.reranker_ref)


# ── lado do filho ────────────────────────────────────────────────────────────────────────────────────────
def child_main(conn: Any, config: ChildConfig) -> None:
    """Alvo do processo `spawn`: configura o ambiente, carrega os modelos uma vez e atende os pedidos do cano."""
    # O Ctrl+C do terminal chega a todo o grupo de processos; o encerramento do filho é sempre do pai.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        prepare_environment()
        runtime = build_runtime(config, lambda message: conn.send(("log", message)))
    except StartupRefused as exc:
        conn.send(("startup_error", exc.code, exc.reason))
        return
    except Exception as exc:  # noqa: BLE001 - nunca repassa o texto da exceção
        conn.send(("startup_error", "model_unavailable", MSG_LOAD_FAILED.format(repo="?", kind=type(exc).__name__)))
        return
    conn.send(("ready", runtime.backend.device))
    handlers = {"batch": runtime.batch, "query": runtime.query, "rerank": runtime.rerank}
    while True:
        try:
            message = conn.recv()
        except (EOFError, KeyboardInterrupt):
            return
        if message is None:
            return
        kind, args = message
        try:
            conn.send(("done", handlers[kind](*args)))
        except ChildError as exc:
            conn.send(("error", exc.code, ""))
        except Exception as exc:  # noqa: BLE001 - só o nome do tipo, nunca o texto (pode conter o trecho)
            conn.send(("error", "inference_failed", type(exc).__name__))


# ── lado do pai ──────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class ModelChild:
    """`InferenceChild` real: um processo `spawn` com os modelos, conduzido por um cano.

    Um pedido por vez (trava interna). `tick` é chamado a cada `TICK_INTERVAL` s enquanto se espera, para manter o
    heartbeat da conexão AMQP do processo principal. Se `tick` levantar, o filho é encerrado para não deixar resposta
    velha no cano.
    """

    config: ChildConfig = field(default_factory=ChildConfig)
    log: Callable[[str], None] = default_log
    request_timeout: float | None = None  # `None` = sem limite (sem medição que sustente um valor)
    target: Callable[..., None] = child_main  # trocável nos testes (o alvo precisa ser importável pelo `spawn`)

    def __post_init__(self) -> None:
        self._ctx = mp.get_context("spawn")  # "fork" é inseguro com PyTorch no macOS
        self._proc: Any = None
        self._conn: Any = None
        self._lock = threading.Lock()
        self.device: str | None = None  # dispositivo informado pelo filho ao ficar pronto (`mps` ou `cpu`)

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.is_alive()

    # ── ciclo de vida
    def start(self, tick: Callable[[], None] | None = None) -> None:
        """Sobe o filho e espera ele carregar os modelos; levanta `ChildError(model_unavailable)` se recusar."""
        with self._lock:
            self._ensure_started(tick or (lambda: None))

    def _spawn(self) -> None:
        parent, child = self._ctx.Pipe()
        self._proc = self._ctx.Process(target=self.target, args=(child, self.config),
                                       name="artigo2md-embedding", daemon=True)
        self._proc.start()
        child.close()
        self._conn = parent

    def _stop(self) -> None:
        proc, conn = self._proc, self._conn
        self._proc = self._conn = None
        if conn is not None:
            try:
                conn.send(None)
            except Exception:  # noqa: BLE001
                pass
        if proc is not None:
            proc.join(5)
            if proc.is_alive():
                proc.terminate()
                proc.join(5)
        if conn is not None:
            conn.close()

    def _kill_and_stop(self) -> None:
        proc = self._proc
        if proc is not None and proc.is_alive():
            proc.kill()
        self._stop()

    def kill(self) -> None:
        """Encerra o filho de imediato, sem esperar a trava (encerramento do worker)."""
        proc = self._proc
        if proc is not None and proc.is_alive():
            proc.kill()
            proc.join(5)

    def shutdown(self) -> None:
        with self._lock:
            self._stop()

    # ── conversa com o filho
    def _receive(self, tick: Callable[[], None], deadline: float | None) -> tuple:
        """Próxima mensagem do filho. Morte do filho ⇒ `ChildCrashed`; prazo vencido ⇒ `ChildError`."""
        while True:
            wait = TICK_INTERVAL
            if deadline is not None:
                wait = max(0.0, min(wait, deadline - time.monotonic()))
            try:
                ready = self._conn.poll(wait)
                if not ready and not self._proc.is_alive():
                    ready = self._conn.poll(0)  # resposta enviada logo antes de morrer ainda vale
                    if not ready:
                        raise EOFError
                message = self._conn.recv() if ready else None
            except (EOFError, OSError):
                self._kill_and_stop()
                raise ChildCrashed() from None
            if message is None:
                if deadline is not None and time.monotonic() >= deadline:
                    self._kill_and_stop()
                    raise ChildError("inference_failed", "prazo do pedido esgotado")
                try:
                    tick()
                except BaseException:
                    self._kill_and_stop()
                    raise
                continue
            if message[0] == "log":
                self.log(str(message[1]))
                continue
            return message

    def _ensure_started(self, tick: Callable[[], None]) -> None:
        if self.alive:
            return
        if self._proc is not None or self._conn is not None:
            self._stop()
        self._spawn()
        message = self._receive(tick, None)
        if message[0] == "ready":
            self.device = str(message[1])
            return
        self._stop()
        if message[0] == "startup_error":
            self.log(str(message[2]))
            raise ChildError(str(message[1]), str(message[2]))
        raise ChildError("inference_failed", MSG_BAD_BACKEND)

    def _request(self, kind: str, args: tuple, tick: Callable[[], None]) -> Any:
        with self._lock:
            self._ensure_started(tick)
            deadline = time.monotonic() + self.request_timeout if self.request_timeout else None
            try:
                self._conn.send((kind, args))
            except (OSError, ValueError):
                self._kill_and_stop()
                raise ChildCrashed() from None
            message = self._receive(tick, deadline)
        if message[0] == "done":
            return message[1]
        if message[0] == "error":
            if message[2]:
                self.log(f"Falha de inferência ({message[2]}).")
            raise ChildError(str(message[1]), str(message[2]))
        raise ChildError("inference_failed", MSG_BAD_BACKEND)

    # ── interface `InferenceChild`
    def run_batch(self, batch: contract.IndexBatch, tick: Callable[[], None]):
        ref, vectors, seconds = self._request(
            "batch", ([(c.ordinal, c.text) for c in batch.chunks], _ref_tuple(batch.model)), tick)
        return ModelRef(*ref), [(int(o), list(v)) for o, v in vectors], float(seconds)

    def embed_query(self, request: contract.EmbedQuery, tick: Callable[[], None]):
        ref, values = self._request("query", (request.query, _ref_tuple(request.model)), tick)
        return ModelRef(*ref), list(values)

    def rerank(self, request: contract.RerankRequest, tick: Callable[[], None]):
        ref, scores = self._request(
            "rerank", (request.query, [(p.id, p.text) for p in request.passages], _ref_tuple(request.model)), tick)
        return ModelRef(*ref), [(int(i), float(s)) for i, s in scores]
