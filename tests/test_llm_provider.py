"""Fábrica `build_provider` e portões compartilhados (tarefa 3.4; SEC-02, SEC-04, SEC-08)."""

from __future__ import annotations

import logging

import httpx
import pytest
from fake_llm import Drop, FakeAnthropicServer, FakeOllamaServer, message_start, ollama_chunk, text_block
from llm_support import KEY, FakeNotice, collect, make_deps, make_vault, request, run

from artigo2md.llm._base import Limits
from artigo2md.llm.anthropic import AnthropicProvider
from artigo2md.llm.ollama import OllamaProvider
from artigo2md.llm.provider import LLMDeps, build_provider


class Settings:
    def __init__(self, provider="anthropic", remote_model="claude-haiku-5-5", local_model="llama3.2:3b"):
        self.provider, self.remote_model, self.local_model = provider, remote_model, local_model


def test_escolhe_o_adaptador_pelo_provedor():
    server = FakeAnthropicServer()
    assert isinstance(build_provider(Settings(), make_deps(server)), AnthropicProvider)
    assert isinstance(build_provider(Settings("ollama"), make_deps(server)), OllamaProvider)
    with pytest.raises(ValueError):
        build_provider(Settings("openai"), make_deps(server))


@pytest.mark.parametrize("bad", ["", "a b", "a/b", "m?x=1", "m#frag", "../x", "m\n", "é", "a" * 129, "https://evil.example"])
def test_modelo_invalido_e_recusado_antes_de_qualquer_cliente(bad):
    deps = LLMDeps(vault=make_vault(), notice_reader=FakeNotice())
    with pytest.raises(ValueError):
        build_provider(Settings(remote_model=bad), deps)
    with pytest.raises(ValueError):
        build_provider(Settings("ollama", local_model=bad), deps)


def test_modelo_local_nao_escolhido_e_recusado():
    with pytest.raises(ValueError):
        build_provider(Settings("ollama", local_model=None), make_deps(FakeOllamaServer()))


@pytest.mark.parametrize("good", ["claude-haiku-5-5", "llama3.2:3b", "gemma4:e2b", "a", "m" * 128])
def test_modelo_valido_entra_so_no_corpo_nunca_na_url(good):
    server = FakeAnthropicServer()
    build_provider(Settings(remote_model=good), make_deps(server))
    p = AnthropicProvider(make_deps(server))
    run(collect(p.stream(request(), model=good)))
    req = server.requests[0]
    assert req.path == "/v1/messages" and req.query == "" and req.body["model"] == good
    ollama = FakeOllamaServer()
    run(collect(OllamaProvider(make_deps(ollama, key=None)).stream(request(), model=good)))
    assert ollama.requests[0].path == "/api/chat" and ollama.requests[0].query == ""


def test_cliente_criado_pela_fabrica_e_seguro_e_fechado_no_aclose():
    deps = LLMDeps(vault=make_vault(), notice_reader=FakeNotice())
    provider = build_provider(Settings(), deps)
    client = provider._deps.client
    assert client.trust_env is False and client.follow_redirects is False
    assert provider._deps.owns_client is True and deps.client is None
    run(provider.aclose())
    assert client.is_closed


def test_cliente_injetado_e_mantido_e_nao_e_fechado_pela_camada():
    server = FakeAnthropicServer()
    deps = make_deps(server)
    provider = build_provider(Settings(), deps)
    assert provider._deps.client is deps.client and provider._deps.owns_client is False
    run(provider.aclose())
    assert not deps.client.is_closed
    run(deps.client.aclose())


@pytest.mark.parametrize(
    "server",
    [
        FakeAnthropicServer(status=429, error_body={"type": "error", "error": {"type": "rate_limit_error", "message": "x"}}),
        FakeAnthropicServer(status=500),
        FakeAnthropicServer(status=529),
        FakeAnthropicServer(status=401),
        FakeAnthropicServer(connect_error=httpx.ConnectError("x")),
        FakeAnthropicServer(events=[message_start(), *text_block(0, ["a"])[:2], Drop()]),
    ],
)
def test_nunca_repete_o_pedido_nem_troca_de_provedor(server):
    provider = build_provider(Settings(), make_deps(server))
    (*_, final) = run(collect(provider.stream(request(), model="claude-haiku-5-5")))
    assert final.error is not None
    assert len(server.requests) == 1  # nenhuma nova tentativa
    assert server.hosts <= {"api.anthropic.com"}  # nenhuma troca para o local
    with pytest.raises(Exception):
        run(provider.generate(request(), model="claude-haiku-5-5"))
    assert len(server.requests) == 2


def test_ollama_falho_nao_tenta_de_novo_nem_cai_para_a_anthropic():
    server = FakeOllamaServer(chat_events=[ollama_chunk("a"), Drop()])
    provider = build_provider(Settings("ollama"), make_deps(server, key=None))
    (*_, final) = run(collect(provider.stream(request(), model="llama3.2:3b")))
    assert final.error.code == "local_unavailable"
    assert [r.path for r in server.requests] == ["/api/chat"] and server.hosts == {"host.docker.internal:11434"}


def test_log_padrao_so_tem_metadados_e_diagnostico_exige_limits_debug(caplog):
    server = FakeOllamaServer(chat_events=[ollama_chunk("RESPOSTA-SECRETA"), *FakeOllamaServer.simple_events([])])
    provider = build_provider(Settings("ollama"), make_deps(server, key=None))
    with caplog.at_level(logging.DEBUG, logger="artigo2md.llm"):
        run(collect(provider.stream(request("PERGUNTA-SECRETA"), model="llama3.2:3b")))
    assert "provedor=ollama" in caplog.text and "modelo=llama3.2:3b" in caplog.text and "duração_ms" in caplog.text
    assert "SECRETA" not in caplog.text
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="artigo2md.llm"):
        server2 = FakeOllamaServer(chat_events=[ollama_chunk("RESPOSTA-SECRETA"), *FakeOllamaServer.simple_events([])])
        run(collect(build_provider(Settings("ollama"), make_deps(server2, key=None, limits=Limits(debug=True))).stream(request("PERGUNTA-SECRETA"), model="llama3.2:3b")))
    assert "PERGUNTA-SECRETA" in caplog.text and "RESPOSTA-SECRETA" in caplog.text
    debug = [r for r in caplog.records if r.name == "artigo2md.llm.debug"]
    assert debug and all(r.name == "artigo2md.llm.debug" for r in caplog.records if "SECRETA" in r.getMessage())


def test_o_erro_registrado_so_leva_o_codigo(caplog):
    server = FakeAnthropicServer(status=500, error_body={"type": "error", "error": {"type": "api_error", "message": f"eco {KEY} e PERGUNTA-SECRETA"}})
    with caplog.at_level(logging.DEBUG, logger="artigo2md.llm"):
        run(collect(build_provider(Settings(), make_deps(server)).stream(request(), model="claude-haiku-5-5")))
    assert "erro=provider_error" in caplog.text and "PERGUNTA-SECRETA" not in caplog.text and KEY not in caplog.text
