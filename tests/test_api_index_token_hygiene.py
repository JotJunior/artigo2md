"""O token de confirmação de remoção nunca vaza (document-index, tarefa 10.5; FR-040; contracts/http-index.md
§Regras transversais): nem em log da API, nem em log de acesso do servidor, nem em URL ou querystring, nem em corpo de
erro de uma tentativa seguinte, nem em histórico, auditoria ou `repr`. O único lugar onde ele aparece é o campo
`confirmation.token` da resposta de recusa que o emite.

Sem banco, sem rede externa e sem modelo: `FakeStore`; o servidor do teste de log de acesso é o uvicorn real em
127.0.0.1 numa porta escolhida pelo sistema.
"""
from __future__ import annotations

import http.client
import json
import logging
import threading
import time

import pytest
import uvicorn
from test_api_index_delete import CHUNKS, DOCS, TOKEN, GuardWorld

from artigo2md.api import removal_guard
from artigo2md.api.app import create_app
from artigo2md.api.errors import ApiError


def collect_tokens(world: GuardWorld, path: str) -> dict[str, str]:
    """Roda recusa, tentativa inválida e confirmação válida; devolve os tokens vistos (todos de teste)."""
    first = world.delete(path=path).json()["confirmation"]["token"]
    bad = world.delete(first, 999, 999, path=path)  # contagem errada: nova confirmação
    second = bad.json()["confirmation"]["token"]
    ok = world.delete(second, world.scope().documents, world.scope().chunks, path=path)
    assert ok.status_code == 204
    return {"first": first, "second": second}


def blob(caplog, capsys) -> str:
    records = " ".join(
        f"{r.getMessage()} {r.exc_text or ''} {r.args!r} {r.name}" for r in caplog.records
    )
    out = capsys.readouterr()
    return f"{records} {out.out} {out.err}"


@pytest.mark.parametrize("target", ["index", "project"])
def test_token_value_never_reaches_any_log_record_or_output(caplog, capsys, target):
    world = GuardWorld(5, sizes=(2, 3, 1, 4, 2))
    path = f"/v1/projects/{world.project.id}" + ("/index" if target == "index" else "")
    with caplog.at_level(logging.DEBUG):
        tokens = collect_tokens(world, path)
    text = blob(caplog, capsys)
    for token in tokens.values():
        assert token not in text
    assert tokens["first"] != tokens["second"]


def test_token_never_reaches_the_history_the_audit_nor_any_repr_or_error_message():
    world = GuardWorld(5, sizes=(2, 3, 1, 4, 2))
    path = f"/v1/projects/{world.project.id}"
    first = world.delete(path=path).json()["confirmation"]["token"]
    bad = world.delete(first, 1, 1, path=path)
    second = bad.json()["confirmation"]["token"]
    assert first not in bad.text  # o corpo da tentativa seguinte traz o token NOVO, nunca o apresentado
    assert world.delete(second, 5, 12, path=path).status_code == 204
    state = world.store._state
    haystack = " ".join(e.message for e in state.events) + repr(state.removal_confirmations) + repr(
        state.deletion_audit) + repr(state.index_removals)
    assert first not in haystack and second not in haystack
    error = ApiError("index_removal_confirmation_invalid", extra={"confirmation": {"token": second}})
    assert second not in repr(error) and second not in str(error) and second not in error.message
    issued = removal_guard.guard.issue_token()
    assert issued.reveal() not in repr(issued) + str(issued)
    assert removal_guard.PresentedConfirmation(token=second, documents=1, chunks=1).__repr__().count(second) == 0


def test_the_token_travels_only_in_a_header_never_in_the_url_or_query_string():
    world = GuardWorld(3)
    data = world.delete().json()["confirmation"]
    with world.client() as client:
        # na URL ou na querystring o token é ignorado: nada é confirmado e nada é apagado
        by_query = client.delete(
            f"/v1/projects/{world.project.id}/index?token={data['token']}&documents=3&chunks=3"
        )
        assert by_query.status_code == 409 and by_query.json()["error"]["code"] == "index_removal_confirmation_required"
        assert data["token"] not in by_query.text
    assert world.scope().documents == 3


def test_the_server_access_log_does_not_write_the_confirmation_headers():
    """Sobe o uvicorn REAL (configuração padrão de log de acesso) e confere que nenhum valor de cabeçalho é escrito."""
    world = GuardWorld(3)
    app = create_app(world.settings, store=world.store)
    records: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage() + " " + repr(record.args))

    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="info", access_log=True, lifespan="off")
    handler = Capture(level=logging.DEBUG)  # depois do `Config`: ele aplica a configuração padrão de log do uvicorn
    access = logging.getLogger("uvicorn.access")
    access.addHandler(handler)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started
        port = server.servers[0].sockets[0].getsockname()[1]

        def delete(headers: dict[str, str]):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            connection.request("DELETE", f"/v1/projects/{world.project.id}/index", headers=headers)
            reply = connection.getresponse()
            body = reply.read()
            connection.close()
            return reply.status, body

        status, body = delete({})
        assert status == 409
        token = json.loads(body)["confirmation"]["token"]
        status, _ = delete({TOKEN: token, DOCS: "3", CHUNKS: "3"})
        assert status == 204
        time.sleep(0.2)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        access.removeHandler(handler)
    assert records, "o log de acesso do uvicorn deveria ter escrito as linhas de pedido"
    joined = " ".join(records)
    assert token not in joined
    assert "x-index-removal" not in joined.lower()
    assert "DELETE" in joined and "409" in joined and "204" in joined  # as linhas existem: só sem cabeçalhos
