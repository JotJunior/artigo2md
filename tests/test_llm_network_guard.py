"""Guarda de rede da camada de LLM: prova SC-001 e SEC-02 (tarefas 3.5.1, 3.5.4, 3.5.5). O guarda geral de loopback fica em `test_network_guard.py` (conftest)."""

from __future__ import annotations

import socket

import httpx
import pytest
from fake_llm import FakeAnthropicServer, FakeOllamaServer
from llm_support import KEY, FakeNotice, collect, make_deps, make_vault, request, run
from network_guard import network_guard

from artigo2md.llm._base import new_client
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.provider import LLMDeps, build_provider
from artigo2md.llm.types import ProviderId


class Settings:
    def __init__(self, provider="anthropic", remote_model="claude-haiku-5-5", local_model="fake-model"):
        self.provider, self.remote_model, self.local_model = provider, remote_model, local_model


def test_guarda_barra_e_registra_tentativas():
    with pytest.raises(AssertionError, match="host fora da lista fixa"):
        with network_guard() as guard:
            with pytest.raises(OSError):
                socket.create_connection(("exemplo.invalido", 80))
            assert guard.attempts == ["exemplo.invalido:80"]
    with network_guard(expected={"api.anthropic.com"}) as guard:
        with pytest.raises(socket.gaierror):
            socket.getaddrinfo("api.anthropic.com", 443)
    guard.assert_only("api.anthropic.com")


def test_pedidos_sem_aviso_sem_chave_e_com_aviso_antigo_nao_abrem_conexao():
    cenarios = [
        {"notice": FakeNotice(versions=())},
        {"key": None},
        {"notice": FakeNotice(versions=(NOTICE_VERSION - 1,))},
    ]
    for kw in cenarios:
        server = FakeAnthropicServer()
        deps = make_deps(server, client=new_client(), **kw)  # cliente REAL: qualquer conexão passaria pelo soquete
        provider = build_provider(Settings(), deps)
        with network_guard() as guard:
            events = run(collect(provider.stream(request(), model="claude-haiku-5-5")))
        guard.assert_no_connection()
        assert events[0].error is not None and server.requests == []


def test_destino_unico_do_modo_remoto_com_proxy_do_ambiente(monkeypatch):
    for var in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
        monkeypatch.setenv(var, "http://proxy.invalido.example:3128")
    deps = LLMDeps(vault=make_vault(), notice_reader=FakeNotice())  # sem cliente: a fábrica cria o padrão
    provider = build_provider(Settings(), deps)
    with network_guard(expected={"api.anthropic.com"}) as guard:
        events = run(collect(provider.stream(request(), model="claude-haiku-5-5")))
    guard.assert_only("api.anthropic.com")
    assert events[-1].error.code == "no_connection"
    run(provider.aclose())


def test_destino_unico_do_modo_local_com_proxy_do_ambiente(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalido.example:3128")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.invalido.example:3128")
    deps = LLMDeps(vault=make_vault(None), notice_reader=None)
    provider = build_provider(Settings("ollama"), deps)
    with network_guard(expected={"host.docker.internal"}) as guard:
        events = run(collect(provider.stream(request(), model="fake-model")))
        probe = run(provider.probe())
    guard.assert_only("host.docker.internal")
    assert events[-1].error.code == "local_unavailable" and probe.reachable is False
    assert {a.split(":")[1] for a in guard.attempts} == {"11434"}
    run(provider.aclose())


def test_cliente_padrao_ignora_proxy_netrc_e_redirecionamento(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalido.example:3128")
    client = new_client()
    assert client.trust_env is False and client.follow_redirects is False
    assert not client._mounts  # nenhum transporte de proxy montado a partir do ambiente
    run(client.aclose())


def test_redirecionamento_para_outro_host_nao_e_seguido_mesmo_com_cliente_que_o_seguiria():
    server = FakeAnthropicServer(status=307, response_headers={"location": "https://evil.example/v1/messages"}, error_body=b"")
    deps = make_deps(server, client=server.client(follow_redirects=True))
    provider = build_provider(Settings(), deps)
    (final,) = run(collect(provider.stream(request(), model="claude-haiku-5-5")))
    assert final.error.code == "provider_error" and server.hosts == {"api.anthropic.com"}


def test_fabrica_nao_oferece_endereco_configuravel():
    import dataclasses
    import inspect

    assert list(inspect.signature(build_provider).parameters) == ["settings", "deps"]
    assert not any("url" in f.name or "host" in f.name or "base" in f.name for f in dataclasses.fields(LLMDeps))
    assert ProviderId.ANTHROPIC.kind == "remote" and ProviderId.OLLAMA.kind == "local"
