"""Contrato de mensagens da fila de indexação e do RPC de consulta, versão de esquema 1 (`contracts/queue-index.md`).

Só biblioteca padrão (e `jobqueue.schema`, que também é só biblioteca padrão): este módulo nunca importa `pika`,
`psutil`, `torch`, `sentence_transformers`, `httpx` nem `llm/`, e por isso pode ser importado pela API e pelo
processo principal do worker. Os nomes de campos, tipos e rotas são `[PROPOSTA — a validar na implementação]` do
contrato; os limites numéricos vêm de research.md, Decision 8, e os que o contrato não fixa estão marcados abaixo.

## Padrão seguido (de `jobqueue/schema.py`, tarefa 6.1.1)

- profundidade máxima de JSON 8, medida SEM analisar o JSON (`json_depth`, reaproveitado de `jobqueue.schema`);
- limite de tamanho do corpo conferido ANTES de ler o JSON (corpo acima do limite nunca chega ao `json.loads`);
- `schema_version` conferida antes dos demais campos; versão desconhecida tem código próprio;
- códigos de erro estáveis (`ERROR_CODES`) e motivo em português; o motivo NUNCA ecoa valor recebido (texto de
  trecho, consulta, nomes de campo desconhecidos): FR-040;
- construtores devolvem dicionários; `encode` produz JSON UTF-8 compacto e confere o limite de saída.

Diferenças deliberadas em relação ao contrato da conversão: aqui TODA chave desconhecida é recusada (o contrato de
indexação diz "chave desconhecida → recusada", sem a tolerância de evolução dos eventos de conversão), e o JSON é
lido recusando `NaN`/`Infinity` e chaves repetidas (nenhum número não finito entra, dec-032).
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import re
import struct
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from ..jobqueue.schema import MAX_JSON_DEPTH, json_depth

SCHEMA_VERSION = 1
SUPPORTED_VERSIONS = (1,)
CONTENT_TYPE = "application/json"

TYPE_INDEX_BATCH = "index_batch"
TYPE_BATCH_EMBEDDED = "batch_embedded"
TYPE_BATCH_FAILED = "batch_failed"
TYPE_EMBED_QUERY = "embed_query"
TYPE_EMBED_QUERY_RESULT = "embed_query_result"
TYPE_RERANK = "rerank"
TYPE_RERANK_RESULT = "rerank_result"
TYPE_RPC_ERROR = "rpc_error"

# `type` não tem ponto e é separado da routing key (como `result` → `job.result` na conversão).
ROUTING_KEYS = {
    TYPE_BATCH_EMBEDDED: "index.batch_embedded",
    TYPE_BATCH_FAILED: "index.batch_failed",
}

# ── limites (contracts/queue-index.md; research.md, Decision 8) ───────────────────────────────────────────────
MAX_INDEX_BATCH_BYTES = 512 * 1024  # pedido `index_batch`
MAX_RPC_REQUEST_BYTES = 512 * 1024  # pedidos `embed_query` e `rerank`
MAX_EVENT_BYTES = 1024 * 1024  # eventos `batch_embedded` e `batch_failed`
MAX_RPC_RESPONSE_BYTES = 1024 * 1024  # respostas do RPC
MIN_CHUNKS, MAX_CHUNKS = 1, 32
MIN_TEXT_CODE_POINTS, MAX_TEXT_CODE_POINTS = 1, 2000
MIN_QUERY_CHARS, MAX_QUERY_CHARS = 1, 1000
MIN_PASSAGES, MAX_PASSAGES = 1, 50
MAX_MESSAGE_CHARS = 500  # `batch_failed.message` e `rpc_error.message`

# `[PROPOSTA — a validar na implementação]`: o contrato não fixa estes domínios; são tetos de sanidade.
MAX_DIMENSION = 4096  # 32 vetores de 4096 floats em base64 ainda cabem em `MAX_EVENT_BYTES`
MAX_MODEL_FIELD_CHARS = 200
# 128 bits em base64 sem preenchimento = 22 caracteres; o teto cobre hexadecimal de 64 bytes.
RUN_NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{22,128}$")
_MAX_INT32 = 2**31 - 1
_MAX_INT64 = 2**63 - 1

# Códigos estáveis -> "tentar de novo?" (tabela "Códigos" do contrato). `low_memory` não conta tentativa: o worker
# devolve a mensagem à fila (nack com requeue), então `False` aqui só diz que NÃO vai à fila `retry`.
ERROR_CODES: dict[str, bool] = {
    "invalid_message": False,
    "unsupported_schema_version": False,
    "model_mismatch": False,
    "model_unavailable": False,
    "low_memory": False,
    "inference_failed": True,
    "batch_refused": False,
    "batch_timeout": False,
    "worker_crashed": True,
}
# O que o worker pode publicar em `batch_failed` (os dois códigos da API e `low_memory` nunca saem do worker assim).
BATCH_FAILED_CODES = frozenset(
    {"invalid_message", "unsupported_schema_version", "model_mismatch", "model_unavailable",
     "inference_failed", "worker_crashed"}
)
# O que o worker pode devolver em `rpc_error` (uma queda do filho não responde: o pedido é descartado).
RPC_ERROR_CODES = frozenset(
    {"invalid_message", "unsupported_schema_version", "model_mismatch", "model_unavailable", "inference_failed"}
)

# Mensagens fixas, em português, sem valor recebido (FR-040).
_MSG_NOT_OBJECT = "O JSON da mensagem deve ser um objeto na raiz."


class ContractError(ValueError):
    """Mensagem fora do contrato. `code` é um de `ERROR_CODES`; `reason` está em português e nunca ecoa valores.

    `run_id` só vem preenchido quando a mensagem trazia um `run_id` inteiro válido (há a quem atribuir a recusa).
    """

    def __init__(self, code: str, reason: str, run_id: int | None = None):
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.run_id = run_id


# ── tipos ─────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ModelRef:
    """Modelo citado numa mensagem. `dimension` é `None` no reordenador (só nome e revisão)."""

    name: str
    revision: str
    dimension: int | None = None


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    text: str


@dataclass(frozen=True)
class IndexBatch:
    run_id: int
    run_nonce: str
    batch_index: int
    batch_count: int
    model: ModelRef
    chunks: tuple[Chunk, ...]
    attempt: int = 1
    schema_version: int = SCHEMA_VERSION


@dataclass(frozen=True)
class Vector:
    ordinal: int
    values: tuple[float, ...]


@dataclass(frozen=True)
class BatchEmbedded:
    run_id: int
    run_nonce: str
    batch_index: int
    batch_count: int
    attempt: int
    model: ModelRef
    vectors: tuple[Vector, ...]
    seconds: float


@dataclass(frozen=True)
class BatchFailed:
    run_id: int
    run_nonce: str
    batch_index: int
    attempt: int
    code: str
    message: str


@dataclass(frozen=True)
class EmbedQuery:
    model: ModelRef
    query: str


@dataclass(frozen=True)
class EmbedQueryResult:
    model: ModelRef
    values: tuple[float, ...]


@dataclass(frozen=True)
class Passage:
    id: int
    text: str


@dataclass(frozen=True)
class RerankRequest:
    model: ModelRef
    query: str
    passages: tuple[Passage, ...]


@dataclass(frozen=True)
class RerankResult:
    model: ModelRef
    scores: tuple[tuple[int, float], ...]


@dataclass(frozen=True)
class RpcError:
    code: str
    message: str


# ── primitivas de validação ───────────────────────────────────────────────────────────────────────────────────
def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fail(reason: str, code: str = "invalid_message", run_id: int | None = None) -> ContractError:
    return ContractError(code, reason, run_id)


def _reject_constant(_name: str) -> Any:
    raise ValueError("constante JSON não finita")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("chave repetida")
        obj[key] = value
    return obj


def _load(body: bytes, limit: int) -> dict:
    """Confere o tamanho (antes de ler o JSON), a profundidade e a sintaxe; devolve o objeto da raiz."""
    if not isinstance(body, (bytes, bytearray)):
        raise _fail("O corpo da mensagem deve ser binário.")
    if len(body) > limit:
        raise _fail(f"Mensagem com {len(body)} bytes, acima do limite de {limit} bytes.")
    if json_depth(bytes(body)) > MAX_JSON_DEPTH:
        raise _fail(f"JSON aninhado demais: o máximo é {MAX_JSON_DEPTH} níveis.")
    try:
        obj = json.loads(
            bytes(body).decode("utf-8"), parse_constant=_reject_constant, object_pairs_hook=_no_duplicate_keys
        )
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise _fail("O corpo da mensagem não é JSON UTF-8 válido.") from None
    if not isinstance(obj, dict):
        raise _fail(_MSG_NOT_OBJECT)
    return obj


def _safe_run_id(obj: Mapping[str, Any]) -> int | None:
    value = obj.get("run_id")
    return value if _is_int(value) and 1 <= value <= _MAX_INT64 else None


def _envelope(obj: Mapping[str, Any], expected_type: str, fields: frozenset[str]) -> None:
    """`schema_version`, `type` e conjunto exato de chaves (a lista de desconhecidas nunca é ecoada)."""
    run_id = _safe_run_id(obj)
    version = obj.get("schema_version")
    if "schema_version" not in obj or not _is_int(version):
        raise _fail("Campo schema_version ausente ou não inteiro.", run_id=run_id)
    if version not in SUPPORTED_VERSIONS:
        supported = ", ".join(str(v) for v in SUPPORTED_VERSIONS)
        raise _fail(
            f"schema_version {version} não suportada; versões suportadas: {supported}.",
            "unsupported_schema_version", run_id,
        )
    if obj.get("type") != expected_type:
        raise _fail(f"Campo type deve ser \"{expected_type}\" nesta mensagem.", run_id=run_id)
    allowed = fields | {"schema_version", "type"}
    for name in sorted(fields):  # nomes da própria lista do contrato: seguros de citar
        if name not in obj:
            raise _fail(f"Campo obrigatório ausente: {name}.", run_id=run_id)
    if set(obj) - allowed:
        count = len(set(obj) - allowed)
        raise _fail(f"A mensagem tem {count} campo(s) desconhecido(s).", run_id=run_id)


def _int_field(obj: Mapping[str, Any], name: str, low: int, high: int, run_id: int | None = None) -> int:
    value = obj[name]
    if not _is_int(value) or not low <= value <= high:
        raise _fail(f"Campo {name} deve ser inteiro entre {low} e {high}.", run_id=run_id)
    return value


def _str_field(obj: Mapping[str, Any], name: str, low: int, high: int, run_id: int | None = None) -> str:
    value = obj[name]
    if not isinstance(value, str) or not low <= len(value) <= high:
        raise _fail(f"Campo {name} deve ser texto de {low} a {high} caracteres.", run_id=run_id)
    try:
        value.encode("utf-8")  # recusa substituto isolado (`\ud800`): não vira UTF-8 nem entra no modelo
    except UnicodeEncodeError:
        raise _fail(f"Campo {name} tem caractere inválido.", run_id=run_id) from None
    return value


def _finite_number(obj: Mapping[str, Any], name: str, run_id: int | None = None) -> float:
    value = obj[name]
    try:
        finite = _is_number(value) and math.isfinite(value)
        number = float(value) if finite else 0.0  # inteiro gigante estoura `float`: também é recusado
    except OverflowError:
        finite = False
    if not finite:
        raise _fail(f"Campo {name} deve ser um número finito.", run_id=run_id)
    return number


def _list_field(obj: Mapping[str, Any], name: str, low: int, high: int, run_id: int | None = None) -> list:
    value = obj[name]
    if not isinstance(value, list) or not low <= len(value) <= high:
        raise _fail(f"Campo {name} deve ser uma lista de {low} a {high} itens.", run_id=run_id)
    return value


def _object_item(item: Any, where: str, keys: frozenset[str], run_id: int | None = None) -> Mapping[str, Any]:
    if not isinstance(item, dict):
        raise _fail(f"Cada item de {where} deve ser um objeto.", run_id=run_id)
    if set(item) != keys:
        raise _fail(f"Os campos de cada item de {where} não seguem o contrato.", run_id=run_id)
    return item


def _model(
    obj: Mapping[str, Any], name: str, *, with_dimension: bool, run_id: int | None = None
) -> ModelRef:
    raw = obj[name]
    keys = frozenset({"name", "revision", "dimension"} if with_dimension else {"name", "revision"})
    if not isinstance(raw, dict) or set(raw) != keys:
        raise _fail(f"Campo {name} não segue o contrato do modelo.", run_id=run_id)
    model_name = _str_field(raw, "name", 1, MAX_MODEL_FIELD_CHARS, run_id)
    revision = _str_field(raw, "revision", 1, MAX_MODEL_FIELD_CHARS, run_id)
    dimension = _int_field(raw, "dimension", 1, MAX_DIMENSION, run_id) if with_dimension else None
    return ModelRef(model_name, revision, dimension)


def _model_dict(model: ModelRef) -> dict:
    out: dict[str, Any] = {"name": model.name, "revision": model.revision}
    if model.dimension is not None:
        out["dimension"] = model.dimension
    return out


# ── vetores (base64 de floats IEEE-754 de 32 bits little-endian) ──────────────────────────────────────────────
def encode_embedding(values: Any) -> str:
    """Base64 dos floats em 32 bits little-endian. Recusa valor não finito (nenhum NaN/infinito sai do worker)."""
    floats = [float(v) for v in values]
    if not floats or any(not math.isfinite(v) for v in floats):
        raise _fail("O vetor precisa ter ao menos um valor e todos finitos.")
    try:
        raw = struct.pack(f"<{len(floats)}f", *floats)
    except (OverflowError, struct.error):
        raise _fail("O vetor tem valor fora do intervalo de 32 bits.") from None
    if any(not math.isfinite(v) for v in struct.unpack(f"<{len(floats)}f", raw)):
        raise _fail("O vetor tem valor fora do intervalo de 32 bits.")
    return base64.b64encode(raw).decode("ascii")


def decode_embedding(text: Any, dimension: int, run_id: int | None = None) -> tuple[float, ...]:
    """Decodifica o vetor e confere o tamanho exato (`dimension × 4` bytes) e a finitude de cada valor."""
    if not isinstance(text, str) or not _is_int(dimension) or not 1 <= dimension <= MAX_DIMENSION:
        raise _fail("O vetor deve ser texto em base64.", run_id=run_id)
    expected_chars = 4 * ((dimension * 4 + 2) // 3)  # tamanho em base64 com preenchimento, sem decodificar nada
    if len(text) != expected_chars:
        raise _fail("O vetor não tem o tamanho esperado para a dimensão do modelo.", run_id=run_id)
    try:
        raw = base64.b64decode(text.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError):
        raise _fail("O vetor não é base64 válido.", run_id=run_id) from None
    if len(raw) != dimension * 4:
        raise _fail("O vetor não tem o tamanho esperado para a dimensão do modelo.", run_id=run_id)
    values = struct.unpack(f"<{dimension}f", raw)
    if any(not math.isfinite(v) for v in values):
        raise _fail("O vetor tem valor não finito.", run_id=run_id)
    return values


def encode(message: Mapping[str, Any], *, max_bytes: int) -> bytes:
    """Corpo da mensagem: JSON UTF-8 compacto, sem `NaN`/`Infinity`, dentro do limite de saída."""
    try:
        body = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeEncodeError):
        raise _fail("A mensagem não pôde ser serializada em JSON UTF-8.") from None
    if len(body) > max_bytes:
        raise _fail(f"Mensagem com {len(body)} bytes, acima do limite de {max_bytes} bytes.")
    return body


# ── index_batch ───────────────────────────────────────────────────────────────────────────────────────────────
_INDEX_BATCH_FIELDS = frozenset(
    {"run_id", "run_nonce", "batch_index", "batch_count", "model", "chunks", "attempt"}
)
_CHUNK_KEYS = frozenset({"ordinal", "text"})


def _run_fields(obj: Mapping[str, Any]) -> tuple[int, str, int | None]:
    run_id = _int_field(obj, "run_id", 1, _MAX_INT64)
    nonce = obj["run_nonce"]
    if not isinstance(nonce, str) or not RUN_NONCE_RE.match(nonce):
        raise _fail("Campo run_nonce inválido.", run_id=run_id)
    return run_id, nonce, run_id


def _validate_index_batch(obj: dict) -> IndexBatch:
    _envelope(obj, TYPE_INDEX_BATCH, _INDEX_BATCH_FIELDS)
    run_id, nonce, rid = _run_fields(obj)
    count = _int_field(obj, "batch_count", 1, _MAX_INT32, rid)
    index = _int_field(obj, "batch_index", 0, _MAX_INT32, rid)
    if index >= count:
        raise _fail("Campo batch_index deve ser menor que batch_count.", run_id=rid)
    attempt = _int_field(obj, "attempt", 1, _MAX_INT32, rid)
    model = _model(obj, "model", with_dimension=True, run_id=rid)
    chunks: list[Chunk] = []
    seen: set[int] = set()
    for item in _list_field(obj, "chunks", MIN_CHUNKS, MAX_CHUNKS, rid):
        item = _object_item(item, "chunks", _CHUNK_KEYS, rid)
        ordinal = _int_field(item, "ordinal", 0, _MAX_INT32, rid)
        if ordinal in seen:
            raise _fail("Há ordinais repetidos em chunks.", run_id=rid)
        seen.add(ordinal)
        chunks.append(Chunk(ordinal, _str_field(item, "text", MIN_TEXT_CODE_POINTS, MAX_TEXT_CODE_POINTS, rid)))
    return IndexBatch(run_id, nonce, index, count, model, tuple(chunks), attempt)


def parse_index_batch(body: bytes) -> IndexBatch:
    """Valida o corpo de um `index_batch` (até 512 KiB) e devolve o objeto tipado; `ContractError` caso contrário."""
    return _validate_index_batch(_load(body, MAX_INDEX_BATCH_BYTES))


def build_index_batch(
    run_id: int,
    run_nonce: str,
    batch_index: int,
    batch_count: int,
    model: ModelRef,
    chunks: Any,
    attempt: int = 1,
) -> dict:
    """Mensagem `index_batch` como dicionário, já conferida pelo mesmo validador do consumidor."""
    message = {
        "schema_version": SCHEMA_VERSION,
        "type": TYPE_INDEX_BATCH,
        "run_id": run_id,
        "run_nonce": run_nonce,
        "batch_index": batch_index,
        "batch_count": batch_count,
        "model": _model_dict(model),
        "chunks": [{"ordinal": c.ordinal, "text": c.text} if isinstance(c, Chunk) else c for c in chunks],
        "attempt": attempt,
    }
    _validate_index_batch(message)
    return message


@dataclass(frozen=True)
class EventIdentity:
    """O que um evento do worker diz sobre si, ANTES de validar o resto: tipo e a quem se atribui (`run_id` e nonce)."""

    type: str
    run_id: int | None
    run_nonce: str | None


def peek_event(body: bytes) -> EventIdentity | None:
    """Tipo, `run_id` e `run_nonce` de um evento (`batch_embedded`/`batch_failed`), ou `None` se o corpo não é um
    objeto JSON dentro dos limites ou não traz `type` textual. Só a identidade: quem chama confere o nonce contra o
    gravado ANTES de tomar qualquer decisão sobre a run (uma recusa só vale para quem prova ser o dono da run)."""
    try:
        obj = _load(body, MAX_EVENT_BYTES)
    except ContractError:
        return None
    kind = obj.get("type")
    if not isinstance(kind, str):
        return None
    nonce = obj.get("run_nonce")
    return EventIdentity(kind, _safe_run_id(obj), nonce if isinstance(nonce, str) and RUN_NONCE_RE.match(nonce) else None)


# ── batch_embedded ────────────────────────────────────────────────────────────────────────────────────────────
_BATCH_EMBEDDED_FIELDS = frozenset(
    {"run_id", "run_nonce", "batch_index", "batch_count", "attempt", "model", "vectors", "seconds"}
)
_VECTOR_KEYS = frozenset({"ordinal", "embedding"})


def _validate_batch_embedded(obj: dict) -> BatchEmbedded:
    _envelope(obj, TYPE_BATCH_EMBEDDED, _BATCH_EMBEDDED_FIELDS)
    run_id, nonce, rid = _run_fields(obj)
    count = _int_field(obj, "batch_count", 1, _MAX_INT32, rid)
    index = _int_field(obj, "batch_index", 0, _MAX_INT32, rid)
    if index >= count:
        raise _fail("Campo batch_index deve ser menor que batch_count.", run_id=rid)
    attempt = _int_field(obj, "attempt", 1, _MAX_INT32, rid)
    model = _model(obj, "model", with_dimension=True, run_id=rid)
    assert model.dimension is not None
    seconds = _finite_number(obj, "seconds", rid)
    if seconds < 0:
        raise _fail("Campo seconds não pode ser negativo.", run_id=rid)
    vectors: list[Vector] = []
    seen: set[int] = set()
    for item in _list_field(obj, "vectors", MIN_CHUNKS, MAX_CHUNKS, rid):
        item = _object_item(item, "vectors", _VECTOR_KEYS, rid)
        ordinal = _int_field(item, "ordinal", 0, _MAX_INT32, rid)
        if ordinal in seen:
            raise _fail("Há ordinais repetidos em vectors.", run_id=rid)
        seen.add(ordinal)
        vectors.append(Vector(ordinal, decode_embedding(item["embedding"], model.dimension, rid)))
    return BatchEmbedded(run_id, nonce, index, count, attempt, model, tuple(vectors), seconds)


def parse_batch_embedded(body: bytes) -> BatchEmbedded:
    """Valida o evento (até 1 MiB): modelo, ordinais, tamanho de cada vetor e finitude de cada float.

    A conferência contra a run (nonce gravado, status, ordinais esperados, modelo vigente) é da API: aqui só o que o
    corpo sozinho já prova.
    """
    return _validate_batch_embedded(_load(body, MAX_EVENT_BYTES))


def build_batch_embedded(
    run_id: int,
    run_nonce: str,
    batch_index: int,
    batch_count: int,
    attempt: int,
    model: ModelRef,
    vectors: Any,
    seconds: float,
) -> dict:
    """Evento `batch_embedded`; `vectors` é um iterável de `Vector` (valores em float) e vira base64."""
    message = {
        "schema_version": SCHEMA_VERSION,
        "type": TYPE_BATCH_EMBEDDED,
        "run_id": run_id,
        "run_nonce": run_nonce,
        "batch_index": batch_index,
        "batch_count": batch_count,
        "attempt": attempt,
        "model": _model_dict(model),
        "vectors": [{"ordinal": v.ordinal, "embedding": encode_embedding(v.values)} for v in vectors],
        "seconds": seconds,
    }
    _validate_batch_embedded(message)
    return message


# ── batch_failed ──────────────────────────────────────────────────────────────────────────────────────────────
_BATCH_FAILED_FIELDS = frozenset({"run_id", "run_nonce", "batch_index", "attempt", "code", "message"})


def _validate_batch_failed(obj: dict) -> BatchFailed:
    _envelope(obj, TYPE_BATCH_FAILED, _BATCH_FAILED_FIELDS)
    run_id, nonce, rid = _run_fields(obj)
    index = _int_field(obj, "batch_index", 0, _MAX_INT32, rid)
    attempt = _int_field(obj, "attempt", 1, _MAX_INT32, rid)
    code = obj["code"]
    if not isinstance(code, str) or code not in BATCH_FAILED_CODES:
        raise _fail("Campo code desconhecido neste evento.", run_id=rid)
    message = _str_field(obj, "message", 0, MAX_MESSAGE_CHARS, rid)
    return BatchFailed(run_id, nonce, index, attempt, code, message)


def parse_batch_failed(body: bytes) -> BatchFailed:
    return _validate_batch_failed(_load(body, MAX_EVENT_BYTES))


def build_batch_failed(
    run_id: int, run_nonce: str, batch_index: int, attempt: int, code: str, message: str
) -> dict:
    """Evento `batch_failed`. `message` (português, sem texto de trecho) é cortado em 500 caracteres."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "type": TYPE_BATCH_FAILED,
        "run_id": run_id,
        "run_nonce": run_nonce,
        "batch_index": batch_index,
        "attempt": attempt,
        "code": code,
        "message": message[:MAX_MESSAGE_CHARS] if isinstance(message, str) else message,
    }
    _validate_batch_failed(payload)
    return payload


# ── RPC embed_query ───────────────────────────────────────────────────────────────────────────────────────────
_EMBED_QUERY_FIELDS = frozenset({"model", "query"})
_EMBED_QUERY_RESULT_FIELDS = frozenset({"model", "embedding"})


def _validate_embed_query(obj: dict) -> EmbedQuery:
    _envelope(obj, TYPE_EMBED_QUERY, _EMBED_QUERY_FIELDS)
    model = _model(obj, "model", with_dimension=True)
    return EmbedQuery(model, _str_field(obj, "query", MIN_QUERY_CHARS, MAX_QUERY_CHARS))


def parse_embed_query(body: bytes) -> EmbedQuery:
    """Pedido de vetorização da consulta (até 512 KiB; consulta de 1 a 1000 caracteres)."""
    return _validate_embed_query(_load(body, MAX_RPC_REQUEST_BYTES))


def build_embed_query(model: ModelRef, query: str) -> dict:
    message = {
        "schema_version": SCHEMA_VERSION,
        "type": TYPE_EMBED_QUERY,
        "model": _model_dict(model),
        "query": query,
    }
    _validate_embed_query(message)
    return message


def _validate_embed_query_result(obj: dict) -> EmbedQueryResult:
    _envelope(obj, TYPE_EMBED_QUERY_RESULT, _EMBED_QUERY_RESULT_FIELDS)
    model = _model(obj, "model", with_dimension=True)
    assert model.dimension is not None
    return EmbedQueryResult(model, decode_embedding(obj["embedding"], model.dimension))


def build_embed_query_result(model: ModelRef, values: Any) -> dict:
    message = {
        "schema_version": SCHEMA_VERSION,
        "type": TYPE_EMBED_QUERY_RESULT,
        "model": _model_dict(model),
        "embedding": encode_embedding(values),
    }
    _validate_embed_query_result(message)
    return message


# ── RPC rerank ────────────────────────────────────────────────────────────────────────────────────────────────
_RERANK_FIELDS = frozenset({"model", "query", "passages"})
_RERANK_RESULT_FIELDS = frozenset({"model", "scores"})
_PASSAGE_KEYS = frozenset({"id", "text"})
_SCORE_KEYS = frozenset({"id", "score"})


def _validate_rerank(obj: dict) -> RerankRequest:
    _envelope(obj, TYPE_RERANK, _RERANK_FIELDS)
    model = _model(obj, "model", with_dimension=False)
    query = _str_field(obj, "query", MIN_QUERY_CHARS, MAX_QUERY_CHARS)
    passages: list[Passage] = []
    seen: set[int] = set()
    for item in _list_field(obj, "passages", MIN_PASSAGES, MAX_PASSAGES):
        item = _object_item(item, "passages", _PASSAGE_KEYS)
        ident = _int_field(item, "id", 0, _MAX_INT64)
        if ident in seen:
            raise _fail("Há identificadores repetidos em passages.")
        seen.add(ident)
        passages.append(Passage(ident, _str_field(item, "text", MIN_TEXT_CODE_POINTS, MAX_TEXT_CODE_POINTS)))
    return RerankRequest(model, query, tuple(passages))


def parse_rerank(body: bytes) -> RerankRequest:
    """Pedido de reordenação (até 512 KiB; 1 a 50 passagens de 1 a 2000 code points)."""
    return _validate_rerank(_load(body, MAX_RPC_REQUEST_BYTES))


def build_rerank(model: ModelRef, query: str, passages: Any) -> dict:
    message = {
        "schema_version": SCHEMA_VERSION,
        "type": TYPE_RERANK,
        "model": _model_dict(model),
        "query": query,
        "passages": [{"id": p.id, "text": p.text} if isinstance(p, Passage) else p for p in passages],
    }
    _validate_rerank(message)
    return message


def _validate_rerank_result(obj: dict) -> RerankResult:
    _envelope(obj, TYPE_RERANK_RESULT, _RERANK_RESULT_FIELDS)
    model = _model(obj, "model", with_dimension=False)
    scores: list[tuple[int, float]] = []
    seen: set[int] = set()
    for item in _list_field(obj, "scores", MIN_PASSAGES, MAX_PASSAGES):
        item = _object_item(item, "scores", _SCORE_KEYS)
        ident = _int_field(item, "id", 0, _MAX_INT64)
        if ident in seen:
            raise _fail("Há identificadores repetidos em scores.")
        seen.add(ident)
        scores.append((ident, _finite_number(item, "score")))
    return RerankResult(model, tuple(scores))


def build_rerank_result(model: ModelRef, scores: Any) -> dict:
    """`scores` é um iterável de pares `(id, pontuação)`."""
    message = {
        "schema_version": SCHEMA_VERSION,
        "type": TYPE_RERANK_RESULT,
        "model": _model_dict(model),
        "scores": [{"id": ident, "score": score} for ident, score in scores],
    }
    _validate_rerank_result(message)
    return message


# ── rpc_error ─────────────────────────────────────────────────────────────────────────────────────────────────
_RPC_ERROR_FIELDS = frozenset({"code", "message"})


def _validate_rpc_error(obj: dict) -> RpcError:
    _envelope(obj, TYPE_RPC_ERROR, _RPC_ERROR_FIELDS)
    code = obj["code"]
    if not isinstance(code, str) or code not in RPC_ERROR_CODES:
        raise _fail("Campo code desconhecido neste erro.")
    return RpcError(code, _str_field(obj, "message", 0, MAX_MESSAGE_CHARS))


def build_rpc_error(code: str, message: str) -> dict:
    """`rpc_error` com código estável; `message` (português, sem texto livre do worker) é cortado em 500."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "type": TYPE_RPC_ERROR,
        "code": code,
        "message": message[:MAX_MESSAGE_CHARS] if isinstance(message, str) else message,
    }
    _validate_rpc_error(payload)
    return payload


# ── respostas do RPC, do ponto de vista da API ────────────────────────────────────────────────────────────────
# Cada função confere o corpo (até 1 MiB) E a coerência com o pedido. Qualquer `ContractError` significa "parte
# indisponível" para a API (FR-017), nunca 500; o `message` de `rpc_error` nunca deve chegar ao cliente.
def _expect_model(actual: ModelRef, expected: ModelRef) -> None:
    same = actual.name == expected.name and actual.revision == expected.revision
    if expected.dimension is not None:
        same = same and actual.dimension == expected.dimension
    if not same:
        raise _fail("O modelo da resposta não é o esperado.", "model_mismatch")


def parse_rpc_response(
    body: bytes, expected_type: str, *, expected_model: ModelRef, expected_ids: frozenset[int] | None = None
) -> EmbedQueryResult | RerankResult | RpcError:
    """Valida a resposta de um RPC: `rpc_error`, ou o tipo esperado com modelo, dimensão, finitude e ids conferidos."""
    obj = _load(body, MAX_RPC_RESPONSE_BYTES)
    kind = obj.get("type")
    if kind == TYPE_RPC_ERROR:
        return _validate_rpc_error(obj)
    validators: dict[str, Callable[[dict], Any]] = {
        TYPE_EMBED_QUERY_RESULT: _validate_embed_query_result,
        TYPE_RERANK_RESULT: _validate_rerank_result,
    }
    if expected_type not in validators or kind != expected_type:
        raise _fail("O tipo da resposta não é o esperado.")
    result = validators[expected_type](obj)
    _expect_model(result.model, expected_model)
    if isinstance(result, RerankResult):
        if expected_ids is None or {ident for ident, _ in result.scores} != set(expected_ids):
            raise _fail("Os identificadores da resposta não são os enviados.")
    return result
