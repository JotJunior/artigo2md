"""Campos serializados das conversas x tabelas de "Representações" de `chat-http.md` (chat-engine, tarefa 7.1.2;
FR-035, SC-009).

O contrato é a fonte: os blocos `json` de `Conversation`, `Message`, `Annotations` e `ActionProposal` são lidos do
Markdown e comparados com o que a API devolve de fato (`POST`/`GET /v1/conversations`, `GET .../messages`, quadros SSE
e confirmação de proposta), com o provedor simulado e sem rede. Campo ausente do contrato, campo do contrato nunca
observado e tipo diferente do documentado reprovam. Também confere a lista de avisos (`notices[].code`).
"""
from __future__ import annotations

import dataclasses
import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from fake_llm import FakeProvider
from fastapi.testclient import TestClient
from llm_support import KEY
from test_api_contract_coverage import representations
from test_api_conversation_proposals import RecordingPublisher
from test_chat_read_tools import World, run

from artigo2md.api.app import create_app
from artigo2md.api.chat import cycle
from artigo2md.api.settings import ApiSettings
from artigo2md.llm.errors import LLMError
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.types import MessageCost, TextDelta, TokenUsage, ToolCall

CONTRACT = Path(__file__).resolve().parents[1] / "docs/specs/chat-engine/contracts/chat-http.md"
TOKEN = "tok-do-app-ABCDEF0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

# Nome bruto no bloco json do contrato (sem aspas) -> marcador de representação aninhada.
_BARE_NAME = re.compile(r'("(?:[^"\\]|\\.)*")|\b([A-Z][A-Za-z]*)\b')
_ANY = "@any"  # só os nomes são conferidos aqui; os tipos da representação aninhada têm teste próprio
_ISO_TOKENS = {"string", "ISO-8601", "decimal em texto"}


# -- leitura do contrato ----------------------------------------------------------------------------------------


def _section(name: str) -> str:
    text = CONTRACT.read_text(encoding="utf-8")
    start = text.index(f"\n### `{name}`")
    following = [i for i in (text.find("\n### ", start + 1), text.find("\n## ", start + 1)) if i != -1]
    return text[start:min(following)] if following else text[start:]


def _documented(name: str) -> dict:
    block = re.search(r"```json\n(.*?)```", _section(name), re.S)
    assert block, f"{name}: bloco json não encontrado em chat-http.md"
    return json.loads(_BARE_NAME.sub(lambda m: m.group(1) or f'"@{m.group(2)}"', block.group(1)))


def _flatten(value, prefix: str = "") -> dict[str, object]:
    """Caminhos pontuados (listas viram `[]`) -> valor-modelo; representações aninhadas (`"@Nome"`) são expandidas."""
    paths: dict[str, object] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            paths.update(_flatten(item, f"{prefix}.{key}" if prefix else key))
        paths[prefix] = value if prefix else None
    elif isinstance(value, list):
        paths[prefix] = value
        for item in value:
            paths.update(_flatten(item, f"{prefix}[]"))
    elif isinstance(value, str) and value.startswith("@"):
        paths[prefix] = value
        paths.update(_nested(value[1:], prefix))
    else:
        paths[prefix] = value
    return paths


def _nested(name: str, prefix: str) -> dict[str, object]:
    if name == "MessageCost":  # `llm-providers/data-model.md`: mesmos nomes de `MessageCost`
        return {f"{prefix}.{f.name}": _ANY for f in dataclasses.fields(MessageCost)}
    if name == "Job":  # `http-api.md`, tabela "Representações"
        return {f"{prefix}.{field}": _ANY for field in representations()["Job"]}  # tipos: test_api_contract_coverage
    return _flatten(_documented(name), prefix)


def doc_paths(name: str) -> dict[str, object]:
    paths = {path: model for path, model in _flatten(_documented(name)).items() if path}
    if name == "Message":
        # "Os campos de cada item são os de `TokenUsage` da `llm-providers`": o exemplo do contrato é um subconjunto.
        shown = {p.removeprefix("usage[].") for p in paths if p.startswith("usage[].")}
        names = {f.name for f in dataclasses.fields(TokenUsage)}
        assert shown <= names, f"usage[] do contrato cita campo que TokenUsage não tem: {sorted(shown - names)}"
        paths = {p: m for p, m in paths.items() if not p.startswith("usage[].")}
        paths.update({f"usage[].{n}": _ANY for n in names})
    return paths


def payload_paths(value, prefix: str = "") -> dict[str, list]:
    found: dict[str, list] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else key
            found.setdefault(path, []).append(item)
            for sub, values in payload_paths(item, path).items():
                found.setdefault(sub, []).extend(values)
    elif isinstance(value, list):
        for item in value:
            found.setdefault(f"{prefix}[]", []).append(item)
            for sub, values in payload_paths(item, f"{prefix}[]").items():
                found.setdefault(sub, []).extend(values)
    return found


def _check_type(path: str, model, value) -> None:
    if model == _ANY:
        return
    if value is None:
        assert isinstance(model, str) and "null" in model.split(" | ") or isinstance(model, (dict, list)) or \
            (isinstance(model, str) and model.startswith("@")) or path.endswith(("page_start", "page_end")), \
            f"{path}: veio nulo, o contrato não permite null"
        return
    if isinstance(model, bool):
        assert isinstance(value, bool), f"{path}: esperado bool"
    elif isinstance(model, int):
        assert isinstance(value, int) and not isinstance(value, bool), f"{path}: esperado inteiro"
    elif isinstance(model, dict):
        assert isinstance(value, dict), f"{path}: esperado objeto"
    elif isinstance(model, list):
        assert isinstance(value, list), f"{path}: esperado lista"
    elif isinstance(model, str) and model.startswith("@"):
        assert isinstance(value, (dict, list)), f"{path}: esperado objeto"
    elif isinstance(model, str):
        tokens = [t for t in model.split(" | ") if t != "null"]
        if set(tokens) <= _ISO_TOKENS:
            assert isinstance(value, str), f"{path}: esperado texto"
            if "ISO-8601" in tokens:
                assert datetime.fromisoformat(value).tzinfo is not None, f"{path}: data sem fuso"
        elif model.startswith("int"):
            assert isinstance(value, int), f"{path}: esperado inteiro"
        elif " | " not in model:  # exemplo literal (ex.: o texto "42" de um numeral): só o tipo texto é documentado
            assert isinstance(value, str), f"{path}: esperado texto"
        else:
            assert value in tokens, f"{path}: {value!r} fora da lista documentada {tokens}"


def assert_matches(name: str, payloads: list[dict], *, require_all: bool = True) -> None:
    documented = doc_paths(name)
    observed: dict[str, list] = {}
    for payload in payloads:
        for path, values in payload_paths(payload).items():
            observed.setdefault(path, []).extend(values)
    extra = set(observed) - set(documented)
    assert not extra, f"{name}: campo fora do contrato: {sorted(extra)}"
    for path, values in observed.items():
        for value in values:
            _check_type(path, documented[path], value)
    if require_all:
        # Nunca observado = o teste não prova o campo; objetos/listas-modelo sem conteúdo não contam.
        missing = {p for p, m in documented.items() if p not in observed and not isinstance(m, (dict, list)) and p}
        missing = {p for p in missing if not any(o.startswith(p + ".") or o.startswith(p + "[]") for o in observed)}
        assert not missing, f"{name}: campo do contrato nunca observado: {sorted(missing)}"


# -- cenário real pela API --------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def observed():
    world = World()
    contract = world.contrato
    provider_ok = FakeProvider([
        [TextDelta("Vou buscar. "), ToolCall("s1", "search_passages", {"query": "CPF-2024"}),
         ToolCall("p1", "propose_action", {"kind": "reprocess", "document_id": contract.id, "reason": "Pedido."})],
        [TextDelta("O prazo é de 42 dias [ref:1] e há outra regra [ref:99].")],
    ])
    provider_error = FakeProvider([[TextDelta("Começo. "), ToolCall("s2", "search_passages", {"query": "prazo"})],
                                  LLMError("provider_overloaded")])
    providers = iter([provider_ok, provider_error])
    settings = ApiSettings.from_env({"ARTIGO2MD_API_APP_TOKEN": TOKEN}, Path("/nonexistent-cwd-for-tests"))
    result: dict = {"frames": []}
    with TestClient(create_app(settings, store=world.store, broker=RecordingPublisher(), rpc_client=world.rpc), base_url="http://127.0.0.1") as client:
        client.app.state.services.build_llm_provider = lambda _settings: next(providers)
        client.put("/v1/assistant/credential", json={"api_key": KEY}, headers=AUTH)
        client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
        created = client.post("/v1/conversations", json={"project_id": world.a.id, "title": "Contrato"}, headers=AUTH).json()
        cid = created["id"]
        text = client.post(f"/v1/conversations/{cid}/messages", json={"content": "Qual o prazo do contrato?"},
                           headers=AUTH).text
        frames = [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:])) for b in text.split("\n\n") if b.startswith("event:")]
        result["frames"] = frames
        # Segunda proposta, no mesmo documento: a confirmação cai em `failed` (job ativo) e traz `failure`.
        answer = run(world.store.list_messages(cid))[1]
        second = run(world.store.create_proposal(cid, answer.id, "convert", contract.id, "contrato.pdf", world.a.id,
                                                 "Outra.", "auto"))
        first = frames[[n for n, _ in frames].index("proposal_created")][1]["proposal"]
        result["confirmed"] = client.post(f"/v1/conversations/{cid}/proposals/{first['id']}/confirm", headers=AUTH).json()
        result["failed"] = client.post(f"/v1/conversations/{cid}/proposals/{second.id}/confirm", headers=AUTH).json()
        result["conversation"] = client.get(f"/v1/conversations/{cid}", headers=AUTH).json()
        result["messages"] = client.get(f"/v1/conversations/{cid}/messages", headers=AUTH).json()["messages"]
        result["listed"] = client.get("/v1/conversations", headers=AUTH).json()["conversations"]
        other = client.post("/v1/conversations", json={"project_id": world.a.id}, headers=AUTH).json()["id"]
        client.post(f"/v1/conversations/{other}/messages", json={"content": "Outra pergunta"}, headers=AUTH)
        result["error_messages"] = client.get(f"/v1/conversations/{other}/messages", headers=AUTH).json()["messages"]
    result["created"] = created
    return result


def test_the_scenario_produced_the_interesting_states(observed):
    answer = observed["messages"][1]
    assert answer["status"] == "completed" and answer["annotations"]["citations"][0]["status"] == "verified"
    assert answer["annotations"]["rejected_citations"] == 1 and answer["annotations"]["numbers"]
    assert [p["status"] for p in answer["proposals"]] == ["confirmed", "failed"]
    assert observed["error_messages"][1]["status"] == "error" and observed["error_messages"][1]["error"]["code"]


def test_conversation_fields_match_the_contract_table(observed):
    payloads = [observed["created"], observed["conversation"], *observed["listed"]]
    assert_matches("Conversation", payloads)
    assert observed["conversation"]["cost"]["unknown_messages"] >= 0


def test_message_fields_match_the_contract_table_including_the_nested_representations(observed):
    payloads = [*observed["messages"], *observed["error_messages"]]
    final = [data["message"] for name, data in observed["frames"] if name == "message_final"]
    assert len(final) == 1
    assert_matches("Message", [*payloads, *final])


def test_action_proposal_fields_match_the_contract_table(observed):
    created = [data["proposal"] for name, data in observed["frames"] if name == "proposal_created"]
    assert len(created) == 1
    assert_matches("ActionProposal", [created[0], observed["confirmed"], observed["failed"]])
    assert observed["confirmed"]["job"] is not None and observed["failed"]["failure"] is not None


def test_annotations_fields_match_the_contract_table(observed):
    annotations = [m["annotations"] for m in observed["messages"] if m["annotations"] is not None]
    assert annotations
    assert_matches("Annotations", annotations)


def test_the_comparison_rejects_an_extra_or_a_wrongly_typed_field(observed):
    good = observed["conversation"]
    with pytest.raises(AssertionError, match="fora do contrato"):
        assert_matches("Conversation", [{**good, "extra": 1}], require_all=False)
    with pytest.raises(AssertionError):
        assert_matches("Conversation", [{**good, "id": "1"}], require_all=False)
    with pytest.raises(AssertionError):
        assert_matches("Conversation", [{**good, "mode": "outro"}], require_all=False)
    with pytest.raises(AssertionError, match="nunca observado"):
        assert_matches("Conversation", [{k: v for k, v in good.items() if k != "title"}])


def test_every_field_is_snake_case_english(observed):
    for name in ("Conversation", "Message", "ActionProposal", "Annotations"):
        for path in doc_paths(name):
            for part in re.split(r"[.\[\]]+", path):
                assert not part or re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)*", part), (name, path)


# -- lista de avisos --------------------------------------------------------------------------------------------


def _notice_table() -> dict[str, str]:
    text = CONTRACT.read_text(encoding="utf-8")
    start = text.index("### Avisos (`notices[].code`)")
    section = text[start:text.index("\n## ", start)]
    rows = re.finditer(r"^\|\s*`([a-z_]+)`\s*\|\s*(.+?)\s*\|\s*$", section, re.M)
    return {m.group(1): m.group(2) for m in rows if m.group(1) != "code"}


def test_the_notice_codes_in_the_contract_are_exactly_the_ones_the_server_can_raise():
    documented = set(_notice_table())
    assert documented == set(cycle.NOTICE_MESSAGES) | {"api_restarted"}
    assert tuple(_notice_table())[:-1] == cycle.NOTICE_ORDER  # a ordem da tabela é a ordem fixa do servidor


def test_the_notices_observed_have_a_documented_code_and_a_portuguese_message(observed):
    documented = set(_notice_table())
    seen = [n for m in observed["messages"] for n in m["notices"]]
    assert {n["code"] for n in seen} >= {"citations_rejected", "numbers_unverified"}
    for notice in seen:
        assert set(notice) == {"code", "message"} and notice["code"] in documented and notice["message"].strip()
