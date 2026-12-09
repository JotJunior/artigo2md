"""Cobertura do contrato publicado (tarefa 11.5; FR-033, SC-008). Sem Docker, sem banco, sem broker.

Compara a aplicação real (`create_app()`) com os contratos em `docs/specs/project-api/contracts/`:

- 11.5.1: as rotas registradas são exatamente as rotas de `http-api.md` e `live-events.md` (nenhuma rota oculta);
- 11.5.2: os campos de cada representação serializada são os da tabela "Representações" e os de `models.py`;
- 11.5.3: `/docs`, `/redoc` e `/openapi.json` respondem 404 e `/health` é o da API base.
"""
from __future__ import annotations

import dataclasses
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from artigo2md import __version__
from artigo2md.api.app import create_app
from artigo2md.api.routes.documents import (
    document_status_to_json,
    document_to_json,
    result_summary_to_json,
    source_to_json,
)
from artigo2md.api.routes.jobs import attempt_to_json, job_to_json, quality_to_json
from artigo2md.api.routes.projects import project_to_json
from artigo2md.api.routes.results import history_event_to_json, result_to_json
from artigo2md.api.settings import ApiSettings
from artigo2md.store import models

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "docs" / "specs" / "project-api" / "contracts"
HTTP_API = CONTRACTS / "http-api.md"
LIVE_EVENTS = CONTRACTS / "live-events.md"
# Rotas do assistente (feature llm-providers, tarefa 4.5.4): o contrato próprio entra na mesma comparação.
ASSISTANT_HTTP = ROOT / "docs" / "specs" / "llm-providers" / "contracts" / "assistant-http.md"
# Rotas do índice (feature document-index, tarefa 8.9): só entram as seções marcadas `> **Implementada**`; o resto do
# contrato segue `[PROPOSTA]` e não pode estar registrado.
INDEX_HTTP = ROOT / "docs" / "specs" / "document-index" / "contracts" / "http-index.md"
INDEX_IMPLEMENTED_MARK = "> **Implementada**"

# Rotas das conversas do assistente (feature chat-engine, fase 6): como no índice, só entram as seções marcadas
# `> **Implementada**`; as demais seguem `[PROPOSTA]` e não podem estar registradas.
CHAT_HTTP = ROOT / "docs" / "specs" / "chat-engine" / "contracts" / "chat-http.md"

# Rotas internas gateway -> API (feature chat-gateway, fase 4): mesma convenção, só as seções `> **Implementada**`.
GATEWAY_ENGINE_HTTP = ROOT / "docs" / "specs" / "chat-gateway" / "contracts" / "gateway-engine-http.md"
# Rotas de gestão local do gateway (feature chat-gateway, fase 5): mesma convenção.
GATEWAY_LOCAL_HTTP = ROOT / "docs" / "specs" / "chat-gateway" / "contracts" / "gateway-local-http.md"

METHODS = ("GET", "POST", "PATCH", "PUT", "DELETE")
NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

# Linha de tabela cuja primeira coluna é "MÉTODO /rota" (com ou sem acento grave e com ou sem querystring).
ROUTE_ROW = re.compile(r"^\|\s*`?(" + "|".join(METHODS) + r")\s+(/[^\s`|?]*)(?:\?[^\s`|]*)?`?")
HEADING_ROUTE = re.compile(r"^##\s+(" + "|".join(METHODS) + r")\s+(/\S+)\s*$")
# Título do contrato do assistente: um ou mais "`MÉTODO /rota`" (ex.: "## `GET /v1/assistant/settings` e `PUT ...`").
ASSISTANT_HEADING = re.compile(r"^##\s")
ASSISTANT_ROUTE = re.compile(r"`(" + "|".join(METHODS) + r")\s+(/v1/[^\s`]+)`")
INDEX_HEADING = re.compile(r"^##\s+(" + "|".join(METHODS) + r")\s+(/v1/\S+)\s*$")
CHAT_HEADING = re.compile(r"^##\s+`(" + "|".join(METHODS) + r")\s+(/v1/[^\s`]+)`\s*$")


def bare_settings() -> ApiSettings:
    return ApiSettings.from_env({}, Path("/nonexistent-cwd-for-tests"))


def documented_routes() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for line in HTTP_API.read_text(encoding="utf-8").splitlines():
        match = ROUTE_ROW.match(line)
        if match:
            found.add((match.group(1), match.group(2)))
    for line in LIVE_EVENTS.read_text(encoding="utf-8").splitlines():
        match = HEADING_ROUTE.match(line)
        if match:
            found.add((match.group(1), match.group(2)))
    for line in ASSISTANT_HTTP.read_text(encoding="utf-8").splitlines():
        if ASSISTANT_HEADING.match(line):
            found.update((m.group(1), m.group(2)) for m in ASSISTANT_ROUTE.finditer(line))
    found |= index_documented_routes()
    found |= chat_documented_routes()
    found |= chat_documented_routes(source=GATEWAY_ENGINE_HTTP)
    found |= chat_documented_routes(source=GATEWAY_LOCAL_HTTP)
    return found


def chat_documented_routes(*, implemented_only: bool = True, source: Path = CHAT_HTTP) -> set[tuple[str, str]]:
    """Rotas das seções de `chat-http.md` (ou de `source`, mesmo formato); por padrão só as que trazem a marca
    `> **Implementada**`."""
    found: set[tuple[str, str]] = set()
    current: tuple[str, str] | None = None
    for line in source.read_text(encoding="utf-8").splitlines():
        heading = CHAT_HEADING.match(line)
        if heading:
            current = (heading.group(1), heading.group(2))
            if not implemented_only:
                found.add(current)
        elif line.startswith("## "):
            current = None
        elif current is not None and line.startswith(INDEX_IMPLEMENTED_MARK):
            found.add(current)
    return found


def index_documented_routes(*, implemented_only: bool = True) -> set[tuple[str, str]]:
    """Rotas das seções de `http-index.md`; por padrão só as que trazem a marca `> **Implementada**`."""
    found: set[tuple[str, str]] = set()
    current: tuple[str, str] | None = None
    for line in INDEX_HTTP.read_text(encoding="utf-8").splitlines():
        heading = INDEX_HEADING.match(line)
        if heading:
            current = (heading.group(1), heading.group(2))
            if not implemented_only:
                found.add(current)
        elif line.startswith("## "):
            current = None
        elif current is not None and line.startswith(INDEX_IMPLEMENTED_MARK):
            found.add(current)
    return found


def registered_routes(app) -> set[tuple[str, str]]:
    """Rotas de negócio e `/health` da aplicação montada, lidas do esquema OpenAPI gerado em memória
    (`app.openapi()`, API pública; a rota `/openapi.json` segue desligada). O FastAPI atual guarda os roteadores
    incluídos em estrutura privada, por isso o esquema é a fonte estável; `include_in_schema=False` é vetado abaixo."""
    found: set[tuple[str, str]] = set()
    for path, operations in app.openapi()["paths"].items():
        for method in operations:
            found.add((method.upper(), path))
    return found


# ── 11.5.1 — rotas registradas x rotas publicadas ───────────────────────────────
def test_the_parser_finds_the_documented_routes():
    """Trava o próprio parser: o contrato tem rotas de todos os grupos e nenhuma duplicata silenciosa."""
    documented = documented_routes()
    assert ("GET", "/v1/projects") in documented
    assert ("GET", "/v1/projects/{project_id}/events") in documented
    assert ("GET", "/v1/status") in documented
    assert ("GET", "/v1/projects/{project_id}/export") in documented
    assert len(documented) >= 25
    assert {
        ("PUT", "/v1/assistant/credential"), ("DELETE", "/v1/assistant/credential"),
        ("GET", "/v1/assistant/credential"), ("GET", "/v1/assistant/notice"),
        ("PUT", "/v1/assistant/notice-acceptance"), ("GET", "/v1/assistant/settings"),
        ("PUT", "/v1/assistant/settings"), ("GET", "/v1/assistant/availability"),
        ("GET", "/v1/assistant/local-provider"),
    } <= documented


def test_registered_routes_are_exactly_the_documented_ones():
    app = create_app(bare_settings())
    registered = registered_routes(app) - {("GET", "/health")}
    documented = documented_routes()
    assert registered - documented == set(), f"rota registrada e não documentada (oculta): {sorted(registered - documented)}"
    assert documented - registered == set(), f"rota documentada e não registrada: {sorted(documented - registered)}"


def test_index_routes_registered_are_exactly_the_implemented_sections_of_the_index_contract():
    """Rota do índice registrada sem a marca `Implementada` no contrato (ou marcada e não registrada) falha aqui."""
    app = create_app(bare_settings())
    registered_index = {(m, p) for m, p in registered_routes(app) if {"index", "search"} & set(p.split("/"))}
    implemented = index_documented_routes()
    assert {("GET", "/v1/projects/{project_id}/index"), ("GET", "/v1/projects/{project_id}/index/documents")} <= implemented
    assert registered_index - implemented == set(), f"rota do índice sem a marca: {sorted(registered_index - implemented)}"
    assert implemented - registered_index == set(), f"marcada e não registrada: {sorted(implemented - registered_index)}"
    assert index_documented_routes(implemented_only=False) >= implemented


def test_chat_routes_registered_are_exactly_the_implemented_sections_of_the_chat_contract():
    """Rota de `/v1/conversations` registrada sem a marca `Implementada` no contrato (ou marcada e não registrada)."""
    app = create_app(bare_settings())
    registered_chat = {(m, p) for m, p in registered_routes(app) if p.startswith("/v1/conversations")}
    implemented = chat_documented_routes()
    assert ("POST", "/v1/conversations") in implemented
    assert registered_chat - implemented == set(), f"rota do chat sem a marca: {sorted(registered_chat - implemented)}"
    assert implemented - registered_chat == set(), f"marcada e não registrada: {sorted(implemented - registered_chat)}"
    assert chat_documented_routes(implemented_only=False) >= implemented


def test_gateway_engine_routes_registered_are_exactly_the_implemented_sections_of_the_engine_contract():
    """Rota de `/v1/gateway-engine` registrada sem a marca `Implementada` no contrato (ou marcada e não registrada)."""
    app = create_app(bare_settings())
    registered = {(m, p) for m, p in registered_routes(app) if p.startswith("/v1/gateway-engine")}
    implemented = chat_documented_routes(source=GATEWAY_ENGINE_HTTP)
    assert ("POST", "/v1/gateway-engine/conversations") in implemented
    assert registered - implemented == set(), f"rota interna sem a marca: {sorted(registered - implemented)}"
    assert implemented - registered == set(), f"marcada e não registrada: {sorted(implemented - registered)}"
    assert chat_documented_routes(implemented_only=False, source=GATEWAY_ENGINE_HTTP) >= implemented


def test_gateway_local_routes_registered_are_exactly_the_implemented_sections_of_the_local_contract():
    """Rota de `/v1/gateway/` registrada sem a marca `Implementada` no contrato (ou marcada e não registrada)."""
    app = create_app(bare_settings())
    registered = {(m, p) for m, p in registered_routes(app) if p.startswith("/v1/gateway/")}
    implemented = chat_documented_routes(source=GATEWAY_LOCAL_HTTP)
    assert ("POST", "/v1/gateway/tokens") in implemented
    assert registered - implemented == set(), f"rota de gestão sem a marca: {sorted(registered - implemented)}"
    assert implemented - registered == set(), f"marcada e não registrada: {sorted(implemented - registered)}"
    assert chat_documented_routes(implemented_only=False, source=GATEWAY_LOCAL_HTTP) >= implemented


def test_health_is_registered_without_prefix_and_business_routes_live_under_v1():
    app = create_app(bare_settings())
    registered = registered_routes(app)
    assert ("GET", "/health") in registered
    others = {path for _, path in registered if path != "/health"}
    assert others and all(path.startswith("/v1/") for path in others)


def test_no_route_is_hidden_from_the_schema_used_by_the_comparison():
    """A comparação lê o esquema; uma rota com `include_in_schema=False` escaparia dela — então ela é proibida."""
    for source in (ROOT / "src" / "artigo2md" / "api").rglob("*.py"):
        assert "include_in_schema" not in source.read_text(encoding="utf-8"), source


def test_every_documented_route_is_listed_in_the_status_column_of_the_contract():
    """Cada rota documentada aparece em linha de tabela ou título — sem rota só no texto corrido."""
    text = (
        HTTP_API.read_text(encoding="utf-8") + LIVE_EVENTS.read_text(encoding="utf-8")
        + ASSISTANT_HTTP.read_text(encoding="utf-8") + INDEX_HTTP.read_text(encoding="utf-8")
        + CHAT_HTTP.read_text(encoding="utf-8") + GATEWAY_ENGINE_HTTP.read_text(encoding="utf-8")
        + GATEWAY_LOCAL_HTTP.read_text(encoding="utf-8")
    )
    for method, path in documented_routes():
        assert f"{method} {path}" in text


# ── 11.5.2 — campos serializados x tabela "Representações" x models.py ──────────
def representations() -> dict[str, dict[str, str]]:
    """Nome da representação -> {campo: texto do tipo} da tabela "Representações" de `http-api.md`."""
    result: dict[str, dict[str, str]] = {}
    inside = False
    for line in HTTP_API.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            inside = line.strip() == "## Representações"
            continue
        if not inside or not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if len(cells) != 2 or not cells[0].startswith("`"):
            continue
        name = cells[0].strip("`")
        result[name] = field_types(cells[1])
    return result


FIELD = re.compile(r"(?:^|, )`([a-z_]+)`((?:[^,(]|\([^)]*\))*)")


def field_types(cell: str) -> dict[str, str]:
    return {match.group(1): match.group(2).strip() for match in FIELD.finditer(cell)}


def inline_document_fields() -> dict[str, str]:
    """`Document` = `id`, `project_id`, ... (linha de `DocumentOutcomes`, fora da tabela)."""
    text = HTTP_API.read_text(encoding="utf-8")
    match = re.search(r"com `Document` = ([^\n(]+)\(`models\.Document`\)", text)
    assert match, "linha de `Document` não encontrada em http-api.md"
    return {name: "" for name in re.findall(r"`([a-z_]+)`", match.group(1))}


def sample(model: type, **overrides):
    values: dict = {}
    for field in dataclasses.fields(model):
        values[field.name] = overrides.get(field.name, None)
    return model(**values)


def build_samples():
    quality = models.QualityRecord(
        score=87.5, accepted=True, tables_found=2, tables_expected=3, chars_per_page=1800.0, issues=("tabela perdida",)
    )
    summary = models.ResultSummary(job_id=7, markdown_path="/data/7/a.md", engine="docling", score=87.5, accepted=True, created_at=NOW)
    return {
        "Project": (project_to_json, models.Project(id=1, name="p", status="active", created_at=NOW, updated_at=NOW), models.Project),
        "Source": (
            source_to_json,
            models.Source(id=1, project_id=1, kind="file", mode="in_place", path="/a.pdf", created_at=NOW),
            models.Source,
        ),
        "DocumentStatus": (
            document_status_to_json,
            models.DocumentStatus(
                document_id=3, project_id=1, source_id=2, path="/a.pdf", status="succeeded",
                latest_job_id=7, latest_job_requested_at=NOW, last_result=summary,
            ),
            models.DocumentStatus,
        ),
        "ResultSummary": (result_summary_to_json, summary, models.ResultSummary),
        "Job": (
            job_to_json,
            models.Job(
                id=7, project_id=1, document_id=3, requested_engine="auto", status="failed", requested_at=NOW,
                started_at=NOW, finished_at=NOW, error_summary="falhou",
            ),
            models.Job,
        ),
        "Quality": (quality_to_json, quality, models.QualityRecord),
        "Attempt": (
            attempt_to_json,
            models.Attempt(id=1, job_id=7, position=1, engine="docling", seconds=1.5, quality=quality, error=None, created_at=NOW),
            models.Attempt,
        ),
        "Result": (
            result_to_json,
            models.Result(job_id=7, markdown_path="/data/7/a.md", engine="docling", quality=quality, created_at=NOW),
            models.Result,
        ),
        "HistoryEvent": (
            history_event_to_json,
            models.HistoryEvent(
                id=1, project_id=1, document_id=3, job_id=7, event_type="job_created", occurred_at=NOW, message="criado"
            ),
            models.HistoryEvent,
        ),
    }


SAMPLES = build_samples()
# Campos da dataclass que o contrato diz NÃO expor, ou propriedades que ele acrescenta.
NOT_EXPOSED = {"Job": {"published_at"}, "Result": {"page_map_status", "page_map_warnings"}}  # `page_map` os agrega
EXTRA_PROPERTIES = {"Result": {"warnings"}}


def test_the_table_lists_every_representation_covered_here():
    assert set(representations()) == set(SAMPLES)


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_serialized_fields_match_the_representations_table(name):
    serializer, instance, _ = SAMPLES[name]
    assert set(serializer(instance)) == set(representations()[name])


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_serialized_fields_match_models_py(name):
    serializer, instance, model = SAMPLES[name]
    expected = {field.name for field in dataclasses.fields(model)}
    expected -= NOT_EXPOSED.get(name, set())
    expected |= EXTRA_PROPERTIES.get(name, set())
    assert set(serializer(instance)) == expected


def assert_matches_representation(name: str, payload: dict) -> None:
    """Confere um payload (de teste ou recebido da API no ar) com a tabela "Representações": mesmos campos, tipos
    e `null` só onde o contrato o permite. Reutilizado pelos testes de integração com a stack real."""
    table = representations()[name]
    assert set(payload) == set(table), f"{name}: campos {sorted(payload)} != contrato {sorted(table)}"
    for field, description in table.items():
        value = payload[field]
        nullable = "null" in description
        if value is None:
            assert nullable, f"{name}.{field} veio nulo mas o contrato não permite null"
            continue
        if field.endswith("_at"):
            assert isinstance(value, str)
            assert datetime.fromisoformat(value).tzinfo is not None, f"{name}.{field} sem fuso"
        elif field == "id" or field.endswith("_id") or description.startswith("int"):
            assert isinstance(value, int) and not isinstance(value, bool), f"{name}.{field}"
        elif description.startswith("number"):
            assert isinstance(value, (int, float)) and not isinstance(value, bool), f"{name}.{field}"
        elif description.startswith("bool"):
            assert isinstance(value, bool), f"{name}.{field}"
        elif description.startswith("object"):
            assert isinstance(value, dict), f"{name}.{field}"
        elif description.startswith("list[str]"):
            assert isinstance(value, list) and all(isinstance(item, str) for item in value), f"{name}.{field}"
        elif "`" in description and description.split("`")[1] in representations():
            assert isinstance(value, dict), f"{name}.{field}"
            assert_matches_representation(description.split("`")[1], value)
        else:
            assert isinstance(value, str), f"{name}.{field}: esperado texto, veio {type(value).__name__}"


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_serialized_values_have_the_documented_types(name):
    serializer, instance, _ = SAMPLES[name]
    assert_matches_representation(name, serializer(instance))


def test_the_type_check_rejects_a_wrong_payload():
    serializer, instance, _ = SAMPLES["Job"]
    good = serializer(instance)
    with pytest.raises(AssertionError):
        assert_matches_representation("Job", {**good, "id": "7"})
    with pytest.raises(AssertionError):
        assert_matches_representation("Job", {**good, "requested_at": None})
    with pytest.raises(AssertionError):
        assert_matches_representation("Job", {**good, "extra": 1})


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_field_names_are_snake_case_english(name):
    for field in representations()[name]:
        assert re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)*", field), field


def test_nested_null_representations_are_serialized_as_null():
    _, status, _ = SAMPLES["DocumentStatus"]
    bare = dataclasses.replace(status, latest_job_id=None, latest_job_requested_at=None, last_result=None)
    payload = document_status_to_json(bare)
    assert payload["latest_job_id"] is None and payload["latest_job_requested_at"] is None
    assert payload["last_result"] is None
    _, attempt, _ = SAMPLES["Attempt"]
    assert attempt_to_json(dataclasses.replace(attempt, quality=None, error="x"))["quality"] is None


def test_document_inside_document_outcomes_matches_models_py():
    expected = {field.name for field in dataclasses.fields(models.Document)}
    assert set(inline_document_fields()) == expected
    instance = models.Document(id=1, project_id=1, source_id=1, path="/a.pdf", created_at=NOW)
    assert set(document_to_json(instance)) == expected


def test_published_at_is_not_exposed_by_any_representation():
    for name in SAMPLES:
        assert "published_at" not in representations()[name]
        serializer, instance, _ = SAMPLES[name]
        assert "published_at" not in serializer(instance)


# ── 11.5.3 — documentação automática desligada e /health da API base ────────────
@pytest.fixture()
def client():
    with TestClient(create_app(bare_settings()), base_url="http://127.0.0.1") as test_client:
        yield test_client


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"])
def test_automatic_documentation_is_off(client, path):
    assert client.get(path).status_code == 404


def test_health_is_identical_to_the_base_contract(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {"status": "ok", "service": "artigo2md-api", "version": __version__}


def test_health_contract_has_no_extra_route_or_field():
    registered = registered_routes(create_app(bare_settings()))
    assert {item for item in registered if item[1].startswith("/health")} == {("GET", "/health")}


# ── 8.9.1 — campos das representações do índice x exemplos de `http-index.md` ───────────────────────────────
def _index_contract_section(heading: str) -> str:
    text = INDEX_HTTP.read_text(encoding="utf-8")
    start = text.index(f"\n## {heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start:end if end != -1 else len(text)]


def _first_json_block(section: str) -> dict:
    import json

    match = re.search(r"```json\n(.*?)```", section, re.S)
    assert match, "seção sem exemplo json"
    return json.loads(match.group(1))


def _shape(value):
    """Árvore de nomes de campo (os valores do exemplo são só marcadores de tipo)."""
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return [_shape(value[0])]
    return None


def test_index_representations_have_exactly_the_documented_fields(tmp_path):
    from test_api_index_sample import add_documents, client_for, finish_runs
    from test_index_service import World

    world = World(tmp_path)
    try:
        add_documents(world, 8)
        with client_for(world) as client:
            base = f"/v1/projects/{world.project.id}/index"
            sample = client.post(f"{base}/sample").json()
            finish_runs(world, sample["request_id"])
            status = client.get(base).json()
            running = client.post(f"/v1/projects/{world.project.id}/index/sample")  # 202: a corrente concluiu
            assert running.status_code == 202
            finish_runs(world, running.json()["request_id"])
            result = client.get(f"{base}/sample").json()
            listing = client.get(f"{base}/documents").json()
            proposal = client.get(f"{base}/sample-proposal").json()
            # `current_request` só existe com pedido em curso: conferido contra a mesma seção do contrato
            open_request = client.post(f"{base}/sample")
            assert open_request.status_code == 202
            in_progress = client.get(base).json()
    finally:
        world.close()

    documented_status = _first_json_block(_index_contract_section("GET /v1/projects/{project_id}/index"))
    for body in (status, in_progress):
        assert set(body) == set(documented_status)
        assert set(body["counts"]) == set(documented_status["counts"])
        assert set(body["embedding_model"]) == set(documented_status["embedding_model"])
    assert set(in_progress["current_request"]) == set(documented_status["current_request"])
    assert _shape(result) == _shape(_first_json_block(
        _index_contract_section("GET /v1/projects/{project_id}/index/sample")))
    prose = _index_contract_section("GET /v1/projects/{project_id}/index/documents")
    item_block = prose[prose.index("Um item por documento"):prose.index("`state` ∈")]
    assert set(listing["documents"][0]) == set(re.findall(r'"([a-z_]+)"', item_block))
    assert set(listing) == {"documents", "total", "limit", "offset"}
    proposal_text = _index_contract_section("GET /v1/projects/{project_id}/index/sample-proposal")
    assert set(proposal) == set(re.findall(r'"([a-z_]+)":', proposal_text.split("\n\n")[1]))
